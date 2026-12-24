import {
  Injectable,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { Kafka, logLevel, type KafkaMessage } from 'kafkajs';
import isUUID from 'validator/lib/isUUID';
import { db, env, transaction } from './common';
import { taskAudience } from './notifications';

const readyToPublish = `consumed_at is null
  and (published_at is null or published_at <= now()-interval '5 minutes')`;

@Injectable()
export class NotificationDelivery
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly topic =
    env.NOTIFICATION_KAFKA_TOPIC || 'defect.notifications.v1';
  private readonly kafka = new Kafka({
    clientId: 'defect-inspection-notifications',
    brokers: (env.KAFKA_BROKERS || '127.0.0.1:19094')
      .split(',')
      .map((broker) => broker.trim()),
    ssl: env.KAFKA_SSL === 'true',
    sasl:
      env.KAFKA_SASL_USERNAME && env.KAFKA_SASL_PASSWORD
        ? {
            mechanism: 'scram-sha-256',
            username: env.KAFKA_SASL_USERNAME,
            password: env.KAFKA_SASL_PASSWORD,
          }
        : undefined,
    connectionTimeout: 3000,
    requestTimeout: 5000,
    retry: { retries: 2 },
    logLevel: logLevel.ERROR,
  });
  private readonly producer = this.kafka.producer({
    allowAutoTopicCreation: false,
  });
  private readonly consumer = this.kafka.consumer({
    groupId: env.NOTIFICATION_KAFKA_GROUP || 'defect-inspection-inbox-v1',
    allowAutoTopicCreation: false,
  });
  private publisherTimer?: NodeJS.Timeout;
  private consumerTimer?: NodeJS.Timeout;
  private publishing?: Promise<void>;
  private connecting?: Promise<void>;
  private producerConnected = false;
  private stopping = false;

  onApplicationBootstrap() {
    this.consumer.on(this.consumer.events.CRASH, ({ payload }) => {
      if (!payload.restart) this.retryConsumer();
    });
    this.runPublisher();
    this.startConsumer();
    this.publisherTimer = setInterval(() => this.runPublisher(), 1000);
  }

  private runPublisher() {
    if (this.stopping || this.publishing) return;
    this.publishing = this.publish()
      .catch(async () => {
        console.warn(
          'Notification outbox delivery failed; pending requests will be retried',
        );
        this.producerConnected = false;
        await this.producer.disconnect().catch(() => {});
      })
      .finally(() => {
        this.publishing = undefined;
      });
  }

  private async publish() {
    // Connect before holding any database locks, and only when work exists.
    if (!this.producerConnected) {
      const pending = await db.query(
        `select 1 from notification_outbox where ${readyToPublish} limit 1`,
      );
      if (!pending.rowCount) return;
      await this.producer.connect();
      this.producerConnected = true;
    }
    await transaction(async (client) => {
      const { rows } = await client.query<{ id: string }>(
        `select id from notification_outbox where ${readyToPublish}
         order by queued_at,id limit 20 for update skip locked`,
      );
      if (!rows.length) return;
      await this.producer.send({
        topic: this.topic,
        acks: -1,
        timeout: 5000,
        messages: rows.map(({ id }) => ({
          key: id,
          value: JSON.stringify({ version: 1, eventId: id }),
        })),
      });
      await client.query(
        'update notification_outbox set published_at=now() where id=any($1::uuid[])',
        [rows.map(({ id }) => id)],
      );
    });
  }

  private startConsumer() {
    if (this.stopping || this.connecting) return;
    this.connecting = (async () => {
      await this.consumer.connect();
      await this.consumer.subscribe({
        topics: [this.topic],
        fromBeginning: true,
      });
      await this.consumer.run({
        eachMessage: ({ message }) => this.consume(message),
      });
    })()
      .catch(async () => {
        await this.consumer.disconnect().catch(() => {});
        this.retryConsumer();
      })
      .finally(() => {
        this.connecting = undefined;
      });
  }

  private retryConsumer() {
    if (this.stopping || this.consumerTimer) return;
    this.consumerTimer = setTimeout(() => {
      this.consumerTimer = undefined;
      this.startConsumer();
    }, 3000);
  }

  private async consume(message: KafkaMessage) {
    let event: { version?: unknown; eventId?: unknown } | null;
    try {
      event = JSON.parse(message.value?.toString() ?? 'null');
    } catch {
      console.warn('Ignoring invalid notification event JSON');
      return;
    }
    if (
      event?.version !== 1 ||
      typeof event.eventId !== 'string' ||
      !isUUID(event.eventId) ||
      message.key?.toString() !== event.eventId
    ) {
      console.warn('Ignoring invalid notification event envelope');
      return;
    }
    // Kafka commits the offset after this statement succeeds. A replay has no
    // effect once consumed_at is set, including after an inbox item is read.
    await db.query(
      `with consumed as (
         update notification_outbox set consumed_at=now()
         where id=$1 and consumed_at is null returning id,task_notice,store_notice
       ), task_delivery as (
         update task_notifications n set delivered=true from consumed c where n.id=c.task_notice
         returning n.*,c.id event_id
       ), store_delivery as (
         update store_notifications n set delivered=true from consumed c where n.id=c.store_notice
         returning n.*,c.id event_id
       )
       insert into notification_push_jobs(event_id,registration,expires_at)
       select n.event_id,d.registration,n.created+interval '24 hours'
       from task_delivery n join inspection_tasks t on t.id=n.task
       join notification_push_devices d on ${taskAudience('d.store', 'd.account', 'd.role')}
       where n.created > now()-interval '24 hours'
       union all
       select n.event_id,d.registration,n.created+interval '24 hours'
       from store_delivery n join notification_push_devices d
         on d.store=n.store and d.account=n.recipient and d.role=n.recipient_role
       where n.created > now()-interval '24 hours'
       on conflict do nothing`,
      [event.eventId],
    );
  }

  async onApplicationShutdown() {
    this.stopping = true;
    clearInterval(this.publisherTimer);
    clearTimeout(this.consumerTimer);
    await Promise.all([this.publishing, this.connecting]);
    await Promise.allSettled([
      this.producer.disconnect(),
      this.consumer.disconnect(),
    ]);
  }
}
