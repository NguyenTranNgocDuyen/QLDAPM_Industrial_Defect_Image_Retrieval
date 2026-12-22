import { ForbiddenException } from '@nestjs/common';
import { Request } from 'express';
import { internal, requireActiveStore } from './common';

export async function membership(req: Request, requireOwner = false) {
  const { store, user } = await internal('store', '/me/store', req);
  if (!store || (requireOwner && store.role !== 'owner'))
    throw new ForbiddenException('Bạn không có quyền thực hiện thao tác này.');
  return { store, user };
}

export async function operatingMembership(req: Request, requireOwner = false) {
  const access = await membership(req, requireOwner);
  requireActiveStore(access.store);
  return access;
}
