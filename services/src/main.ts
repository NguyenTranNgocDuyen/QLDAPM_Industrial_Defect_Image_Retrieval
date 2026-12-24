import 'reflect-metadata';
import { NestFactory } from '@nestjs/core';
import {
  Module,
  Controller,
  Get,
  Optional,
  ServiceUnavailableException,
} from '@nestjs/common';
import { NestExpressApplication } from '@nestjs/platform-express';
import { connect, db, env, ports, Service } from './common';
import { Identity } from './identity';
import { OtpStore } from './otp-store';
import { startApplicationMail } from './store-application-mail';
import { Stores } from './store';
import { KnowledgeController, startKnowledge } from './knowledge';
import { Notifications, startReminders } from './notifications';
import { NotificationDelivery } from './notification-delivery';
import { NotificationDevices, NotificationPush } from './notification-push';
import { Tasks } from './tasks';
import { Receipts } from './receipts';
import { Inspection } from './inspection';
import { gateway } from './gateway';
import { Request, Response, NextFunction } from 'express';

const name = process.argv[2] as Service;
if (
  !Object.hasOwn(ports, name) ||
  !env.INTERNAL_KEY ||
  env.INTERNAL_KEY.length < 32
)
  throw Error('Check service name and INTERNAL_KEY');
if (name === 'identity' && (!env.OTP_KEY || env.OTP_KEY.length < 32))
  throw Error('Configure OTP_KEY');
@Controller()
class Health {
  constructor(@Optional() private readonly otp?: OtpStore) {}

  @Get('ready') async ready() {
    try {
      await db.query('select 1');
      await this.otp?.ready();
      return { status: 'UP' };
    } catch {
      throw new ServiceUnavailableException();
    }
  }
}
@Module({
  providers: [
    ...(name === 'identity' ? [OtpStore] : []),
    ...(name === 'inspection' ? [NotificationDelivery, NotificationPush] : []),
  ],
  controllers:
    name === 'gateway'
      ? []
      : [
          Health,
          { identity: Identity, store: Stores, inspection: Inspection }[name],
          ...(name === 'inspection' ? [Tasks, Notifications, NotificationDevices, Receipts] : []),
          ...(name === 'store' ? [KnowledgeController] : []),
        ],
})
class App {}
async function start() {
  if (name !== 'gateway') await connect(name);
  const app = await NestFactory.create<NestExpressApplication>(App, {
    bodyParser: name !== 'gateway',
    logger: ['warn', 'error'],
  });
  app.disable('x-powered-by');
  if (name === 'identity' || name === 'inspection') app.enableShutdownHooks();
  if (name === 'gateway') gateway(app);
  else
    app.use((req: Request, res: Response, next: NextFunction) => {
      if (req.headers['x-internal'] !== env.INTERNAL_KEY) {
        res.sendStatus(403);
        return;
      }
      next();
    });
  await app.listen(Number(env.PORT || ports[name]), env.HOST || '127.0.0.1');
  if (name === 'inspection') startReminders();
  if (name === 'store') {
    startKnowledge();
    startApplicationMail();
  }
  console.log(name, 'ready');
}
start().catch((e) => {
  console.error(name, 'startup failed', e.code || e.name);
  process.exit(1);
});
