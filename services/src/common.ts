import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  HttpException,
  ServiceUnavailableException,
  UnauthorizedException,
} from '@nestjs/common';
import { Pool, PoolClient } from 'pg';
import { Request } from 'express';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import isEmail from 'validator/lib/isEmail';
import isUUID from 'validator/lib/isUUID';

export const ports = {
  gateway: 8080,
  identity: 3811,
  store: 3812,
  inspection: 3813,
};
export type Service = keyof typeof ports;
export const env = process.env;
export const address = (name: Service) =>
  env[name.toUpperCase() + '_URL'] || 'http://127.0.0.1:' + ports[name];
export const historyPageSize = 20;
export function historyOffset(page: unknown) {
  if (page === undefined) return null;
  if (typeof page !== 'string' || !/^\d{1,7}$/.test(page) || Number(page) > 1_000_000)
    throw new BadRequestException('Trang lịch sử không hợp lệ.');
  return Number(page) * historyPageSize;
}
export function field(raw: unknown, max = 120, min = 1) {
  if (
    typeof raw !== 'string' ||
    raw.trim().length < min ||
    raw.trim().length > max ||
    /[\x00-\x1f]/.test(raw)
  )
    throw new BadRequestException('Vui lòng kiểm tra lại thông tin.');
  return raw.trim();
}
export function requireActiveStore(store: { status: string }) {
  if (store.status === 'suspended')
    throw new ForbiddenException('Cửa hàng đang tạm ngừng hoạt động.');
}
export function emailOf(value: unknown) {
  const email = field(value, 254).toLowerCase();
  if (!isEmail(email))
    throw new BadRequestException('Địa chỉ email không hợp lệ.');
  return email;
}
export function uuid(value: unknown) {
  if (typeof value !== 'string' || !isUUID(value))
    throw new BadRequestException('Mã không hợp lệ.');
  return value;
}
export let db: Pool;
export async function connect(service: Service) {
  const prefix = service.toUpperCase();
  db = new Pool({
    host: env.DB_HOST || '127.0.0.1',
    port: Number(env.DB_PORT || 15470 + ports[service] - 3810),
    database: service,
    user: service,
    password: env[prefix + '_PASSWORD'],
    connectionTimeoutMillis: 3500,
  });
  db.on('error', () =>
    console.error(service, 'database connection interrupted'),
  );
  await db.query(readFileSync('migrations/' + service + '.sql', 'utf8'));
  if (service === 'store') {
    await db.query('create extension if not exists vector with schema public');
    await db.query(readFileSync('migrations/knowledge.sql', 'utf8'));
  }
}
export async function transaction<T>(
  fn: (client: PoolClient) => Promise<T>,
): Promise<T> {
  const c = await db.connect();
  try {
    await c.query('begin');
    const value = await fn(c);
    await c.query('commit');
    return value;
  } catch (error: any) {
    await c.query('rollback');
    if (error.code === '23505')
      throw new ConflictException(
        'Tài khoản đã được sử dụng. Vui lòng kiểm tra lại.',
      );
    throw error;
  } finally {
    c.release();
  }
}
export async function internal(
  service: Service,
  path: string,
  req: Pick<Request, 'headers'>,
  body?: unknown,
  timeoutMs = 5000,
) {
  try {
    const res = await fetch(address(service) + path, {
      method: body ? 'POST' : 'GET',
      redirect: 'error',
      headers: {
        'x-internal': env.INTERNAL_KEY!,
        authorization: req.headers.authorization || '',
        'x-request-id': String(req.headers['x-request-id'] || ''),
        'content-type': 'application/json',
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });
    const data = (await res.json()) as any;
    if (!res.ok) throw new HttpException(data, res.status);
    return data;
  } catch (e) {
    if (e instanceof HttpException) throw e;
    throw new ServiceUnavailableException('Dịch vụ tạm thời không khả dụng.');
  }
}
export function sessionDigest(req: Request) {
  const header = req.headers.authorization;
  if (!header?.match(/^Bearer [a-f0-9]{64}$/))
    throw new UnauthorizedException('Phiên đã hết hạn. Vui lòng đăng nhập lại.');
  return createHash('sha256').update(header.slice(7)).digest('hex');
}
export interface Account {
  id: string;
  email: string;
  name: string;
  admin: boolean;
  otpVerified?: boolean;
}
export async function account(req: Request): Promise<Account> {
  if (!req.headers.authorization) throw new UnauthorizedException();
  return internal('identity', '/auth/me', req);
}
export const worker = (kind: string) =>
  kind === 'phone'
    ? env.PHONE_URL || 'http://127.0.0.1:8000'
    : env.KEYBOARD_URL || 'http://127.0.0.1:8001';
