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
async function bind(c: PoolClient, store: string, user: Account, role: string) {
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
          'select s.*,m.role from members m join stores s on m.store=s.id where m.account=$1 and m.active',
          [user.id],
        )
      ).rows[0] || null;
    return { user, store };
  }
  @Get('platform/stores') async list(@Req() req: Request) {
    if (!(await account(req)).admin) throw forbidden();
    return (
      await db.query(
        "select s.*,m.email as owner,a.email as creator from stores s join members m on s.id=m.store and m.role='owner' join audit a on s.id=a.store and a.action='create' order by s.created desc",
      )
    ).rows;
  }
  @Post('platform/stores') async create(@Req() req: Request, @Body() b: any) {
    const actor = await account(req);
    if (!actor.admin) throw forbidden();
    const target = await internal('identity', '/internal/find', req, {
      email: emailOf(b.email),
    });
    return transaction(async (c) => {
      const store = (
        await c.query(
          'insert into stores(name,contact) values($1,$2) returning *',
          [field(b.name, 80), field(b.contact ?? '', 160, 0)],
        )
      ).rows[0];
      await bind(c, store.id, target, 'owner');
      await audit(c, store.id, actor, 'create', target.email);
      return store;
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
    const profiles = (await internal('identity', '/internal/profiles', req, {
      ids: current.map((m) => m.account),
    })) as Pick<Account, 'id' | 'name' | 'email'>[];
    const byId = new Map(profiles.map((p) => [p.id, p]));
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
