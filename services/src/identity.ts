import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Get,
  HttpException,
  Logger,
  Patch,
  Post,
  Req,
  ServiceUnavailableException,
  UnauthorizedException,
} from '@nestjs/common';
import {
  createHash,
  createHmac,
  randomBytes,
  randomInt,
  randomUUID,
  scrypt,
  timingSafeEqual,
} from 'node:crypto';
import { promisify } from 'node:util';
import { Agent } from 'undici';
import { lookup } from 'node:dns';
import { OAuth2Client } from 'google-auth-library';
import { Request } from 'express';
import { db, emailOf, env, field, transaction, Account, sessionDigest, uuid } from './common';

const googleClient = new OAuth2Client({
  transporterOptions: { timeout: 8000, retry: false },
});
const derive = promisify(scrypt);
const hash = (s: string) => createHash('sha256').update(s).digest('hex');
const resetGrantPurpose = 'reset-verified';
const mac = (email: string, purpose: string, id: string, code: string) =>
  createHmac('sha256', env.OTP_KEY!)
    .update(JSON.stringify([email, purpose, id, code]))
    .digest('hex');
const denied = () =>
  new UnauthorizedException('Phiên đã hết hạn. Vui lòng đăng nhập lại.');
function password(p: unknown) {
  if (typeof p !== 'string' || p.length < 6 || p.length > 128 || !p.trim())
    throw new BadRequestException('Mật khẩu cần từ 6 đến 128 ký tự.');
  return p;
}
export async function encode(
  p: string,
  salt = randomBytes(16).toString('hex'),
) {
  return (
    salt +
    ':' +
    ((await derive(password(p), salt, 64)) as Buffer).toString('hex')
  );
}
async function matches(p: string, digest: string) {
  const actual = await encode(p, digest.split(':')[0]);
  return timingSafeEqual(Buffer.from(actual), Buffer.from(digest));
}
function profile(row: any): Account {
  const { id, email, name } = row;
  return {
    id,
    email,
    name,
    admin: email === env.ADMIN_EMAIL?.trim().toLowerCase(),
  };
}
let mailAddressOffset = 0;
const mailDispatcher = new Agent({
  connect: {
    timeout: 3000,
    autoSelectFamily: true,
    autoSelectFamilyAttemptTimeout: 250,
    lookup(hostname, options, callback) {
      lookup(hostname, { all: true }, (error, addresses) => {
        if (error || !addresses.length) {
          callback(error || new Error('No provider addresses'), '', 4);
          return;
        }
        const offset = mailAddressOffset++ % addresses.length;
        const rotated = [
          ...addresses.slice(offset),
          ...addresses.slice(0, offset),
        ];
        if (options.all) {
          (callback as any)(null, rotated);
        } else {
          callback(null, rotated[0].address, rotated[0].family);
        }
      });
    },
  },
});
let sender = env.BREVO_SENDER_EMAIL?.trim();
const mailLogger = new Logger('IdentityMail');
class MailProviderError extends Error {
  constructor(
    readonly operation: string,
    readonly status: number,
  ) {
    super('Mail provider rejected request');
  }
}
async function send(
  email: string,
  purpose: string,
  code: string,
  eventId: string,
) {
  const deadline = AbortSignal.timeout(22000);
  try {
    const api = async (path: string, body?: any) => {
      let res: Response | undefined;
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          res = await fetch('https://api.brevo.com/v3/' + path, {
            ...{ dispatcher: mailDispatcher },
            method: body ? 'POST' : 'GET',
            headers: {
              'api-key': env.BREVO_MAIL_API_KEY!,
              'content-type': 'application/json',
            },
            body: body ? JSON.stringify(body) : undefined,
            signal: AbortSignal.any([deadline, AbortSignal.timeout(7000)]),
            redirect: 'error',
          });
          break;
        } catch (error) {
          if (deadline.aborted || attempt === 2) throw error;
        }
      }
      if (!res) throw new Error('No mail response');
      if (!res.ok) {
        await res.body?.cancel();
        throw new MailProviderError(path, res.status);
      }
      return res.json() as Promise<any>;
    };
    if (!sender) {
      const active = (await api('senders')).senders.filter(
        (s: any) => s.active,
      );
      if (active.length !== 1) throw new MailProviderError('resolve-sender', 0);
      sender = active[0].email;
    }
    const action = purpose === 'register' ? 'đăng ký' : 'đặt lại mật khẩu';
    await api('smtp/email', {
      headers: { idempotencyKey: eventId },
      sender: { email: sender, name: 'Defect' },
      to: [{ email }],
      subject: 'Mã ' + action + ' Defect',
      textContent:
        'Mã ' +
        action +
        ' của bạn là ' +
        code +
        '. Mã có hiệu lực trong 5 phút. Không chia sẻ mã này. Nếu bạn không yêu cầu, hãy bỏ qua thư.',
    });
  } catch (error) {
    const cause =
      error instanceof MailProviderError
        ? error.operation + ' HTTP ' + error.status
        : error instanceof Error && error.name === 'TimeoutError'
          ? 'request timed out'
          : 'connection or invalid provider response';
    mailLogger.warn('OTP delivery unavailable (' + cause + ')');
    throw new ServiceUnavailableException(
      'Không gửi được mã xác minh. Vui lòng thử lại sau.',
    );
  }
}
@Controller()
export class Identity {
  @Get('auth/me') async me(@Req() req: Request) {
    const row = (
      await db.query(
        'select a.* from sessions s join accounts a on s.account=a.id where digest=$1 and expires>now()',
        [sessionDigest(req)],
      )
    ).rows[0];
    if (!row) throw denied();
    return profile(row);
  }
  @Post('internal/profiles') async profiles(@Body() body: any) {
    if (!Array.isArray(body.ids)) throw new BadRequestException();
    return (
      await db.query(
        'select id,name,email from accounts where id=any($1::uuid[])',
        [body.ids],
      )
    ).rows;
  }
  @Post('internal/push-session') async pushSession(@Body() body: any) {
    const digest = body?.digest;
    if (typeof digest !== 'string' || !/^[a-f0-9]{64}$/.test(digest))
      throw new BadRequestException();
    const { rowCount } = await db.query(
      'select 1 from sessions where digest=$1 and account=$2 and expires>now()',
      [digest, uuid(body?.account)],
    );
    return { allowed: rowCount === 1 };
  }
  @Post('internal/find') async lookup(@Body() body: any) {
    const row = (
      await db.query('select id,email,name from accounts where email=$1', [
        emailOf(body.email),
      ])
    ).rows[0];
    if (!row || profile(row).admin)
      throw new BadRequestException('Không tìm thấy tài khoản đủ điều kiện.');
    return row;
  }

  @Get('auth/providers') providers() {
    return { google: { serverClientId: env.GOOGLE_SERVER_CLIENT_ID || null } };
  }
  @Post('auth/google') async google(@Body() body: any) {
    const clientId = env.GOOGLE_SERVER_CLIENT_ID?.trim();
    if (!clientId)
      throw new ServiceUnavailableException(
        'Đăng nhập Google chưa được cấu hình.',
      );
    const idToken = field(body.idToken, 8192);
    if (!/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(idToken)) {
      throw new UnauthorizedException(
        'Thông tin đăng nhập Google không hợp lệ.',
      );
    }
    let payload;
    try {
      const ticket = await googleClient.verifyIdToken({
        idToken,
        audience: clientId,
      });
      payload = ticket.getPayload();
    } catch {
      throw new UnauthorizedException(
        'Không xác minh được tài khoản Google. Vui lòng đăng nhập lại.',
      );
    }
    if (!payload?.sub || !payload.email || payload.email_verified !== true) {
      throw new UnauthorizedException(
        'Google chưa xác minh địa chỉ email này.',
      );
    }
    const email = emailOf(payload.email);
    const authoritative = email.endsWith('@gmail.com') || Boolean(payload.hd);
    return transaction(async (c) => {
      await c.query('select pg_advisory_xact_lock(hashtextextended($1,0))', [
        'google-email:' + email,
      ]);
      let row = (
        await c.query(
          'select * from accounts where google_subject=$1 for update',
          [payload.sub],
        )
      ).rows[0];
      if (!row) {
        row = (
          await c.query('select * from accounts where email=$1 for update', [
            email,
          ])
        ).rows[0];
        if (row) {
          if (row.google_subject || !authoritative) {
            throw new ConflictException(
              'Email này đã có tài khoản. Vui lòng đăng nhập bằng email và mật khẩu.',
            );
          }
          row = (
            await c.query(
              'update accounts set google_subject=$1 where id=$2 returning *',
              [payload.sub, row.id],
            )
          ).rows[0];
        } else {
          row = (
            await c.query(
              'insert into accounts(email,name,password,google_subject) values($1,$2,null,$3) returning *',
              [
                email,
                field(payload.name || email.split('@')[0], 80),
                payload.sub,
              ],
            )
          ).rows[0];
        }
      }
      const value = randomBytes(32).toString('hex');
      await c.query(
        "insert into sessions values($1,$2,now()+interval '14 days')",
        [hash(value), row.id],
      );
      return { token: value, user: profile(row) };
    });
  }
  @Post('auth/register') register(@Req() req: Request, @Body() b: any) {
    return this.issue(req, b, 'register');
  }
  @Post('auth/forgot-password') forgot(@Req() req: Request, @Body() b: any) {
    return this.issue(req, b, 'reset');
  }
  @Post('auth/resend-otp') resend(@Req() req: Request, @Body() b: any) {
    return this.issue(req, b, b.purpose === 'reset' ? 'reset' : 'register');
  }
  private async issue(req: Request, b: any, purpose: string) {
    const email = emailOf(b.email),
      ip = String(req.headers['x-client-ip']);
    const id = randomUUID(),
      code = randomInt(1000000).toString().padStart(6, '0');
    const pending =
      purpose === 'register'
        ? { id, name: field(b.name, 80), password: await encode(b.password) }
        : { id };
    const digest = mac(email, purpose, id, code);
    const deliver = await transaction(async (c) => {
      for (const key of ['ip:' + ip, 'email:' + email])
        await c.query('select pg_advisory_xact_lock(hashtextextended($1,0))', [
          key,
        ]);
      await c.query("delete from sends where sent<now()-interval '1 hour'");
      await c.query('delete from challenges where expires<=now()');
      const counts = (
        await c.query(
          "select count(*) filter(where email=$1) as mail,count(*) filter(where ip=$2) as ip,count(*) filter(where email=$1 and sent>now()-interval '60 seconds') as recent from sends",
          [email, ip],
        )
      ).rows[0];
      if (counts.mail >= 5 || counts.ip >= 20 || counts.recent > 0)
        throw new HttpException(
          'Đã đạt giới hạn gửi mã. Vui lòng đợi rồi thử lại.',
          429,
        );
      await c.query('insert into sends values($1,$2,now())', [email, ip]);
      const exists = (
        await c.query('select 1 from accounts where email=$1', [email])
      ).rowCount;
      if (Boolean(exists) !== (purpose === 'reset')) return false;
      await c.query(
        "insert into challenges values($1,$2,$3,$4,0,now()+interval '5 minutes') on conflict(email,purpose) do update set digest=excluded.digest,pending=excluded.pending,attempts=0,expires=excluded.expires",
        [email, purpose, digest, pending],
      );
      return true;
    });
    if (deliver)
      try {
        await send(email, purpose, code, id);
      } catch (e) {
        await db.query('delete from challenges where digest=$1', [digest]);
        throw e;
      }
    return { id, expiresIn: 300 };
  }
  @Post('auth/verify-otp') verify(@Body() b: any) {
    return this.redeem(b, 'register');
  }
  @Post('auth/verify-reset-otp') verifyReset(@Body() b: any) {
    return this.redeem(b, 'reset');
  }
  private async redeem(b: any, purpose: 'register' | 'reset') {
    const email = emailOf(b?.email),
      code = field(b?.code, 6, 6),
      id = field(b?.id, 36, 36);
    const result = await transaction(async (c) => {
      // Keep the account and challenge lock order consistent with password changes.
      const user = purpose === 'reset' ? (
        await c.query('select id from accounts where email=$1 for update', [email])
      ).rows[0] : null;
      if (purpose === 'reset' && !user) return null;
      const row = (
        await c.query(
          'select * from challenges where email=$1 and purpose=$2 and expires>now() and attempts<5 for update',
          [email, purpose],
        )
      ).rows[0];
      if (!row || id !== row.pending.id) return null;
      if (
        !timingSafeEqual(
          Buffer.from(row.digest),
          Buffer.from(mac(email, purpose, id, code)),
        )
      ) {
        await c.query(
          'update challenges set attempts=attempts+1 where email=$1 and purpose=$2',
          [email, purpose],
        );
        return null;
      }
      await c.query('delete from challenges where email=$1 and purpose=$2', [email, purpose]);
      if (purpose === 'register') {
        await c.query(
          'insert into accounts(email,name,password) values($1,$2,$3)',
          [email, row.pending.name, row.pending.password],
        );
        return { ok: true };
      }
      const resetToken = randomBytes(32).toString('hex');
      await c.query(
        `insert into challenges(email,purpose,digest,pending,expires)
         values($1,$2,$3,$4,now()+interval '5 minutes')
         on conflict(email,purpose) do update set digest=excluded.digest,
         pending=excluded.pending,expires=excluded.expires`,
        [email, resetGrantPurpose, hash(resetToken), { account: user.id }],
      );
      return { resetToken, expiresIn: 300 };
    });
    if (!result)
      throw new BadRequestException(
        'Mã không đúng, đã hết hạn hoặc email không đủ điều kiện.',
      );
    return result;
  }
  @Post('auth/reset-password') async reset(@Body() b: any) {
    const email = emailOf(b?.email);
    const invalidGrant = () => new BadRequestException(
      'Phiên đặt lại mật khẩu không hợp lệ hoặc đã hết hạn. Hãy yêu cầu mã mới.',
    );
    if (typeof b?.resetToken !== 'string' || !/^[a-f0-9]{64}$/.test(b.resetToken))
      throw invalidGrant();
    const next = password(b.password);
    return transaction(async (c) => {
      const user = (
        await c.query('select id from accounts where email=$1 for update', [email])
      ).rows[0];
      if (!user) throw invalidGrant();
      const grant = await c.query(
        `delete from challenges where email=$1 and purpose=$2 and digest=$3
         and pending->>'account'=$4 and expires>clock_timestamp()`,
        [email, resetGrantPurpose, hash(b.resetToken), user.id],
      );
      if (!grant.rowCount) throw invalidGrant();
      await c.query('update accounts set password=$1 where id=$2', [await encode(next), user.id]);
      await c.query('delete from sessions where account=$1', [user.id]);
      await c.query('delete from challenges where email=$1', [email]);
      return { ok: true };
    });
  }
  @Post('auth/login') async login(@Body() b: any) {
    const email = emailOf(b.email);
    const row = (
      await db.query('select * from accounts where email=$1', [email])
    ).rows[0];
    const valid = await matches(
      b.password,
      row?.password || '0'.repeat(32) + ':' + '0'.repeat(128),
    );
    if (!row || !row.password || !valid)
      throw new UnauthorizedException('Email hoặc mật khẩu không đúng.');
    const value = randomBytes(32).toString('hex');
    await transaction(async (c) => {
      const current = (
        await c.query('select password from accounts where id=$1 for update', [
          row.id,
        ])
      ).rows[0];
      if (current.password !== row.password) throw denied();
      await c.query('delete from sessions where expires<=now()');
      await c.query(
        "insert into sessions values($1,$2,now()+interval '14 days')",
        [hash(value), row.id],
      );
    });
    return { token: value, user: profile(row) };
  }
  @Post('auth/logout') async logout(@Req() req: Request) {
    await db.query('delete from sessions where digest=$1', [sessionDigest(req)]);
    return { ok: true };
  }
  @Patch('auth/me') async update(@Req() req: Request, @Body() b: any) {
    const user = await this.me(req);
    return profile(
      (
        await db.query('update accounts set name=$1 where id=$2 returning *', [
          field(b.name, 80),
          user.id,
        ])
      ).rows[0],
    );
  }
  @Post('auth/change-password') async change(
    @Req() req: Request,
    @Body() b: any,
  ) {
    const user = await this.me(req);
    return transaction(async (c) => {
      const row = (
        await c.query('select password from accounts where id=$1 for update', [
          user.id,
        ])
      ).rows[0];
      if (!row.password)
        throw new BadRequestException(
          'Hãy dùng Quên mật khẩu để tạo mật khẩu bằng email đã xác minh.',
        );
      if (!(await matches(b.current, row.password)))
        throw new BadRequestException('Mật khẩu hiện tại không đúng.');
      await c.query('update accounts set password=$1 where id=$2', [
        await encode(b.password),
        user.id,
      ]);
      await c.query('delete from sessions where account=$1', [user.id]);
      await c.query('delete from challenges where email=$1', [user.email]);
      return { ok: true };
    });
  }
}
