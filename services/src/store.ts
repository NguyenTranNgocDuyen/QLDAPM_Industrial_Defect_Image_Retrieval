import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Get,
  ForbiddenException,
  NotFoundException,
  Param,
  Patch,
  Post,
  Query,
  Req,
} from '@nestjs/common';
import { Request } from 'express';
import { PoolClient } from 'pg';
import {
  account,
  Account,
  db,
  emailOf,
  field,
  historyOffset,
  historyPageSize,
  internal,
  requireActiveStore,
  transaction,
  uuid,
} from './common';

const forbidden = () =>
  new ForbiddenException('Bạn không có quyền thực hiện thao tác này.');
async function audit(
  c: PoolClient,
  store: string,
  user: Account,
  action: string,
  target: string,
  reason: string | null = null,
) {
  await c.query(
    'insert into audit(store,actor,email,action,target,reason) values($1,$2,$3,$4,$5,$6)',
    [store, user.id, user.email, action, target, reason],
  );
}
async function profilesById(req: Request, ids: string[]) {
  if (!ids.length) return new Map<string, Pick<Account, 'id' | 'name' | 'email'>>();
  const profiles: Pick<Account, 'id' | 'name' | 'email'>[] = await internal(
    'identity', '/internal/profiles', req, { ids: [...new Set(ids)] },
  );
  return new Map(profiles.map((profile) => [profile.id, profile]));
}
async function lockMembership(c: PoolClient, accountId: string) {
  await c.query('select pg_advisory_xact_lock(hashtextextended($1, 0))', [accountId]);
}
async function bind(c: PoolClient, store: string, user: Account, role: string) {
  await lockMembership(c, user.id);
  await c
    .query(
      `insert into members(store,account,email,name,role) values($1,$2,$3,$4,$5)
 on conflict(store,account) do update set active=true,name=excluded.name where not members.active returning account`,
      [store, user.id, user.email, user.name, role],
    )
    .then((r) => {
      if (!r.rowCount)
        throw new ConflictException('Tài khoản đang thuộc cửa hàng này.');
    });
}
async function owner(req: Request, store: string) {
  const user = await account(req);
  if (
    user.admin ||
    !(
      await db.query(
        "select 1 from members where store=$1 and account=$2 and role='owner'",
        [uuid(store), user.id],
      )
    ).rowCount
  )
    throw forbidden();
  return user;
}
// Lock before checking the role again so a concurrent transfer invalidates stale writes.
async function manage(
  store: string,
  user: Account,
  fn: (c: PoolClient) => Promise<void>,
) {
  return transaction(async (c) => {
    const current = await c.query('select status from stores where id=$1 for update', [store]);
    if (
      !(
        await c.query(
          "select 1 from members where store=$1 and account=$2 and role='owner'",
          [store, user.id],
        )
      ).rowCount
    )
      throw forbidden();
    requireActiveStore(current.rows[0]);
    await fn(c);
    return { ok: true };
  });
}

async function createStore(c: PoolClient, actor: Account, target: Account, name: string, contact: string) {
  const store = (await c.query(
    'insert into stores(name,contact) values($1,$2) returning *', [name, contact],
  )).rows[0];
  await bind(c, store.id, target, 'owner');
  await audit(c, store.id, actor, 'create', target.email);
  return store;
}

@Controller()
export class Stores {
  @Post('internal/push-membership') async pushMembership(@Body() body: any) {
    const { rowCount } = await db.query(
      'select 1 from members where store=$1 and account=$2 and role=$3 and active',
      [uuid(body?.store), uuid(body?.account), body?.role],
    );
    return { allowed: rowCount === 1 };
  }

  @Get('me/store') async context(@Req() req: Request) {
    const user = await account(req);
    if (user.admin) return { user, store: null };
    const store =
      (
        await db.query(
          `select s.*,m.role,(select account from members o where o.store=s.id and o.role='owner' and o.active) as owner_account from members m join stores s on m.store=s.id where m.account=$1 and m.active`,
          [user.id],
        )
      ).rows[0] || null;
    if (store) return { user, store };
    const application = (await db.query(
      'select id,name,contact,status,reason,created,reviewed from store_applications where account=$1 order by created desc limit 1',
      [user.id],
    )).rows[0] ?? null;
    return { user, store, application };
  }
  @Post('me/store-applications') async apply(@Req() req: Request, @Body() body: any) {
    const user = await account(req);
    if (user.admin) throw forbidden();
    const name = field(body?.name, 80), contact = field(body?.contact ?? '', 160, 0);
    return transaction(async (c) => {
      await lockMembership(c, user.id);
      if ((await c.query('select 1 from members where account=$1 and active', [user.id])).rowCount)
        throw new ConflictException('Tài khoản đã thuộc một cửa hàng.');
      const result = await c.query(
        `insert into store_applications(account,applicant_name,email,name,contact) values($1,$2,$3,$4,$5)
         on conflict(account) where status='pending' do nothing returning id,status`,
        [user.id,user.name,user.email,name,contact],
      );
      if (!result.rowCount) throw new ConflictException('Bạn đã có đơn đang chờ duyệt.');
      return result.rows[0];
    });
  }
  @Get('platform/store-applications') async applications(@Req() req: Request) {
    if (!(await account(req)).admin) throw forbidden();
    return (await db.query(
      `select id,applicant_name,email,name,contact,created from store_applications
       where status='pending' order by created,id`,
    )).rows;
  }
  @Post('platform/store-applications/:id/review') async review(
    @Req() req: Request, @Param('id') id: string, @Body() body: any,
  ) {
    const actor = await account(req);
    if (!actor.admin) throw forbidden();
    const status = body?.status;
    if (status !== 'approved' && status !== 'rejected') throw new BadRequestException('Quyết định không hợp lệ.');
    const reason = status === 'rejected' ? field(body.reason, 500) : null;
    return transaction(async (c) => {
      const target = (await c.query('select account from store_applications where id=$1', [uuid(id)])).rows[0];
      if (!target) throw new NotFoundException('Không tìm thấy đơn.');
      await lockMembership(c, target.account);
      const app = (await c.query('select * from store_applications where id=$1 for update', [id])).rows[0];
      if (app.status !== 'pending') throw new ConflictException('Đơn đã được xử lý.');
      let storeId = null;
      if (status === 'approved') {
        const target = {id: app.account, email: app.email, name: app.applicant_name, admin: false};
        const store = await createStore(c, actor, target, app.name, app.contact);
        storeId = store.id;
      }
      await c.query(
        `update store_applications set status=$2,reason=$3,store=$4,reviewer=$5,reviewed=now(),mail_due=now() where id=$1`,
        [app.id,status,reason,storeId,actor.id],
      );
      return {status};
    });
  }
  @Get('platform/stores') async list(@Req() req: Request) {
    if (!(await account(req)).admin) throw forbidden();
    const { rows } = await db.query(
      `select s.*,m.account as owner_id,a.actor as creator_id,m.email as owner,a.email as creator
       from stores s
       join members m on s.id=m.store and m.role='owner'
       join audit a on s.id=a.store and a.action='create'
       order by s.created desc`,
    );
    const profiles = await profilesById(req, rows.flatMap((row) => [row.owner_id, row.creator_id]));
    return rows.map(({ owner_id, creator_id, owner, creator, ...store }) => ({
      ...store,
      owner: profiles.get(owner_id)?.email ?? owner,
      creator: profiles.get(creator_id)?.email ?? creator,
    }));
  }
  @Post('platform/stores') async create(@Req() req: Request, @Body() b: any) {
    const actor = await account(req);
    if (!actor.admin) throw forbidden();
    const target = await internal('identity', '/internal/find', req, {
      email: emailOf(b.email),
    });
    return transaction(async (c) => {
      return createStore(c, actor, target, field(b.name, 80), field(b.contact ?? '', 160, 0));
    });
  }
  @Patch('platform/stores/:id/status') async changeStatus(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() body: any,
  ) {
    const actor = await account(req);
    if (!actor.admin) throw forbidden();
    const storeId = uuid(id);
    const { status, version, reason: rawReason } = body ?? {};
    if (status !== 'active' && status !== 'suspended')
      throw new BadRequestException('Trạng thái cửa hàng không hợp lệ.');
    if (!Number.isSafeInteger(version) || version < 0)
      throw new BadRequestException('Thiếu phiên bản trạng thái cửa hàng.');
    if (typeof rawReason !== 'string' || !rawReason.trim())
      throw new BadRequestException('Vui lòng nhập lý do.');
    const reason = field(rawReason, 500);
    return transaction(async (c) => {
      const current = (
        await c.query('select * from stores where id=$1 for update', [storeId])
      ).rows[0];
      if (!current) throw new NotFoundException('Không tìm thấy cửa hàng.');
      if (current.status_version !== version || current.status === status)
        throw new ConflictException('Trạng thái đã thay đổi. Hãy tải lại danh sách cửa hàng.');
      const updated = (
        await c.query(
          'update stores set status=$2,status_version=status_version+1 where id=$1 returning *',
          [storeId, status],
        )
      ).rows[0];
      await audit(c, storeId, actor, status === 'suspended' ? 'suspend' : 'reopen', updated.name, reason);
      return updated;
    });
  }
  @Get('platform/stores/:id/audit') async platformHistory(
    @Req() req: Request,
    @Param('id') id: string,
    @Query('page') page?: string,
  ) {
    if (!(await account(req)).admin) throw forbidden();
    const storeId = uuid(id);
    const offset = historyOffset(page) ?? 0;
    if (!(await db.query('select 1 from stores where id=$1', [storeId])).rowCount)
      throw new NotFoundException('Không tìm thấy cửa hàng.');
    return (
      await db.query(
        "select * from audit where store=$1 and action in ('suspend','reopen') order by id desc limit $2 offset $3",
        [storeId, historyPageSize, offset],
      )
    ).rows;
  }
  @Patch('stores/:id') async edit(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() b: any,
  ) {
    const actor = await owner(req, id);
    return manage(id, actor, async (c) => {
      const name = field(b.name, 80),
        contact = field(b.contact ?? '', 160, 0);
      await c.query('update stores set name=$1,contact=$2 where id=$3', [
        name,
        contact,
        id,
      ]);
      await audit(c, id, actor, 'edit', name + ' · ' + contact);
    });
  }
  @Get('stores/:id/members') async members(
    @Req() req: Request,
    @Param('id') id: string,
  ) {
    await owner(req, id);
    const rows = (
      await db.query(
        'select * from members where store=$1 order by active desc,role,name',
        [id],
      )
    ).rows;
    const current = rows.filter((m) => m.active);
    const byId = await profilesById(req, current.map((m) => m.account));
    for (const member of current) {
      const profile = byId.get(member.account);
      member.name = profile?.name ?? member.name;
      member.email = profile?.email ?? member.email;
    }
    return rows;
  }
  @Post('stores/:id/members') async add(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() b: any,
  ) {
    const actor = await owner(req, id);
    const target = await internal('identity', '/internal/find', req, {
      email: emailOf(b.email),
    });
    return manage(id, actor, async (c) => {
      await bind(c, id, target, 'staff');
      await audit(c, id, actor, 'add', target.email);
    });
  }
  @Patch('stores/:id/members/:member') async change(
    @Req() req: Request,
    @Param('id') id: string,
    @Param('member') member: string,
    @Body() b: any,
  ) {
    const actor = await owner(req, id);
    return manage(id, actor, async (c) => {
      const target = (
        await c.query(
          "select * from members where store=$1 and account=$2 and role='staff'",
          [id, uuid(member)],
        )
      ).rows[0];
      if (!target) throw forbidden();
      if (b.action === 'transfer' && target.active) {
        await c.query(
          "update members set role='staff' where store=$1 and account=$2",
          [id, actor.id],
        );
        await c.query(
          "update members set role='owner' where store=$1 and account=$2",
          [id, member],
        );
      } else if (
        (b.action === 'revoke' && target.active) ||
        (b.action === 'restore' && !target.active)
      ) {
        await c.query(
          'update members set active=$1 where store=$2 and account=$3',
          [!target.active, id, member],
        );
      } else
        throw new BadRequestException(
          'Thao tác không phù hợp với trạng thái thành viên.',
        );
      await audit(c, id, actor, b.action, target.email);
    });
  }
  @Get('stores/:id/audit') async history(
    @Req() req: Request,
    @Param('id') id: string,
    @Query('page') page?: string,
  ) {
    await owner(req, id);
    return (
      await db.query('select id,store,actor,email,action,target,created from audit where store=$1 order by id desc limit $2 offset $3', [
        id,
        historyPageSize,
        historyOffset(page) ?? 0,
      ])
    ).rows;
  }
}
