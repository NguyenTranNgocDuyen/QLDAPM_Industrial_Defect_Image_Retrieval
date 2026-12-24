import {
  Body,
  Controller,
  Delete,
  Injectable,
  OnApplicationBootstrap,
  OnApplicationShutdown,
  Param,
  Post,
  Req,
} from '@nestjs/common';
import { Request } from 'express';
import { applicationDefault, initializeApp } from 'firebase-admin/app';
import { getMessaging, type Message } from 'firebase-admin/messaging';
import type { PoolClient } from 'pg';
import {
  account,
  db,
  env,
  field,
  internal,
  sessionDigest,
  transaction,
  uuid,
} from './common';
import { taskAudience } from './notifications';
import { membership } from './task-access';

@Controller('notifications/devices')
export class NotificationDevices {
  @Post(':id') async register(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() body: any,
  ) {
    const installation = uuid(id);
    const fid = field(body?.fid, 128, 20);
    const { store, user } = await membership(req);
    return transaction(async (client) => {
      // Serializes ownership changes for the same FID after reinstall or account switch.
      await client.query('select pg_advisory_xact_lock(42138,hashtext($1))', [
        fid,
      ]);
      await client.query(
        'delete from notification_push_devices where fid=$1 and installation<>$2',
        [fid, installation],
      );
      await client.query(
        `insert into notification_push_devices(installation,account,store,role,session_digest,fid)
         values($1,$2,$3,$4,$5,$6)
         on conflict(installation) do update
         set account=excluded.account,store=excluded.store,role=excluded.role,
             session_digest=excluded.session_digest,fid=excluded.fid,registration=gen_random_uuid()
         where (notification_push_devices.account,notification_push_devices.store,
                notification_push_devices.role,notification_push_devices.session_digest,
                notification_push_devices.fid)
           is distinct from (excluded.account,excluded.store,excluded.role,excluded.session_digest,excluded.fid)`,
        [installation, user.id, store.id, store.role, sessionDigest(req), fid],
      );
      return { registered: true };
    });
  }

  @Delete(':id') async unregister(
    @Req() req: Request,
    @Param('id') id: string,
  ) {
    const user = await account(req);
    await db.query(
      'delete from notification_push_devices where installation=$1 and account=$2 and session_digest=$3',
      [uuid(id), user.id, sessionDigest(req)],
    );
    return { registered: false };
  }
}

type Device = {
  installation: string;
  registration: string;
  account: string;
  store: string;
  role: string;
  session_digest: string;
  fid: string;
};

async function pushAuthorized(device: Device) {
  const request = { headers: {} };
  const [session, member] = await Promise.all([
    internal('identity', '/internal/push-session', request, {
      digest: device.session_digest,
      account: device.account,
    }),
    internal('store', '/internal/push-membership', request, {
      account: device.account,
      store: device.store,
      role: device.role,
    }),
  ]);
  return session.allowed === true && member.allowed === true;
}

type PushJob = {
  event_id: string;
  registration: string;
  notice: string;
  expires_at: Date;
  visible: boolean;
  title: string | null;
  message: string | null;
  kind: string;
  device: string;
  receipt: string | null;
};

export async function deliverNextPush(
  client: Pick<PoolClient, 'query'>,
  send: (message: Message) => Promise<string>,
  authorize: (device: Device) => Promise<boolean> = pushAuthorized,
) {
  const {
    rows: [job],
  } = await client.query<PushJob>(
    `select j.event_id,j.registration,j.expires_at,coalesce(n.id,s.id) notice,s.title,s.message,s.receipt,n.kind,t.device,
            coalesce((n.id is not null and ${taskAudience('d.store', 'd.account', 'd.role')}
              and not exists(select 1 from notification_reads r where r.notice=n.id and r.account=d.account))
             or (s.id is not null and s.delivered and s.store=d.store and s.recipient=d.account
                 and d.role=s.recipient_role and s.read_at is null),false) visible
     from notification_push_jobs j
     join notification_outbox o on o.id=j.event_id
     left join notification_push_devices d on d.registration=j.registration
     left join task_notifications n on n.id=o.task_notice
     left join inspection_tasks t on t.id=n.task
     left join store_notifications s on s.id=o.store_notice
     where j.finished_at is null and j.next_attempt_at<=now()
     order by j.next_attempt_at,j.event_id,j.registration limit 1 for update of j skip locked`,
  );
  if (!job) return false;
  const key = [job.event_id, job.registration];
  const finish = (sent: boolean) =>
    client.query(
      'update notification_push_jobs set finished_at=now(),sent_at=case when $3 then now() end where event_id=$1 and registration=$2',
      [...key, sent],
    );
  if (!job.visible || job.expires_at.getTime() <= Date.now()) {
    await finish(false);
    return true;
  }
  const {
    rows: [device],
  } = await client.query<Device>(
    'select * from notification_push_devices where registration=$1 for update',
    [job.registration],
  );
  if (!device) {
    await finish(false);
    return true;
  }
  try {
    if (!(await authorize(device))) {
      await client.query(
        'delete from notification_push_devices where registration=$1',
        [job.registration],
      );
      await finish(false);
      return true;
    }
    const ttl = Math.min(3600000, job.expires_at.getTime() - Date.now());
    if (ttl <= 0) {
      await finish(false);
      return true;
    }
    const taskTitles: Record<string,string> = {
      assigned: 'Bạn được giao việc', rescheduled: 'Lịch kiểm tra đã thay đổi',
      due_soon: 'Công việc sắp đến hạn', overdue: 'Công việc đã quá hạn',
      submitted: 'Có bản nộp chờ duyệt', approved: 'Bản nộp đã được duyệt', rework: 'Cần kiểm tra lại',
    };
    const body = job.message ?? job.device;
    const chars = Array.from(body);
    await send({
      fid: device.fid,
      notification: { title: job.title ?? taskTitles[job.kind] ?? 'Công việc Defect',
        body: chars.length > 300 ? chars.slice(0,300).join('') + '…' : body },
      data: {
        recipient: device.account,
        store: device.store,
        notice: job.notice,
        ...(job.receipt ? { receipt: job.receipt } : {}),
      },
      android: {
        priority: 'high',
        ttl,
        notification: {
          channelId: 'defect_notifications',
          tag: job.notice,
          visibility: 'private',
        },
      },
    });
    await finish(true);
  } catch (error) {
    const code = (error as { code?: string }).code;
    if (code === 'messaging/installation-id-not-registered') {
      await client.query(
        'delete from notification_push_devices where registration=$1',
        [job.registration],
      );
      await finish(false);
    } else {
      await client.query(
        `update notification_push_jobs set attempts=attempts+1,
         next_attempt_at=least(expires_at,now()+make_interval(secs=>least(3600,power(2,least(attempts+1,12)))::int))
         where event_id=$1 and registration=$2`,
        key,
      );
      console.warn('FCM notification delivery retry scheduled');
    }
  }
  return true;
}

@Injectable()
export class NotificationPush
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private timer?: NodeJS.Timeout;
  private draining?: Promise<void>;
  private stopping = false;

  onApplicationBootstrap() {
    if (env.FCM_ENABLED !== 'true') return;
    try {
      const projectId = env.FCM_PROJECT_ID?.trim();
      if (!projectId) throw new Error('Missing Firebase project ID');
      const messaging = getMessaging(
        initializeApp(
          { projectId, credential: applicationDefault() },
          'defect-notifications',
        ),
      );
      this.timer = setInterval(() => {
        if (this.stopping || this.draining) return;
        this.draining = this.drain((message) => messaging.send(message))
          .catch(() => {
            console.warn('FCM notification worker will retry');
          })
          .finally(() => {
            this.draining = undefined;
          });
      }, 2000);
    } catch {
      console.error(
        'FCM notification worker unavailable; check Firebase configuration',
      );
    }
  }

  private async drain(send: (message: Message) => Promise<string>) {
    for (let count = 0; count < 5 && !this.stopping; count++) {
      if (!(await transaction((client) => deliverNextPush(client, send))))
        break;
    }
  }

  async onApplicationShutdown() {
    this.stopping = true;
    clearInterval(this.timer);
    await this.draining;
  }
}
