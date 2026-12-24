import {
  Injectable,
  Logger,
  OnApplicationShutdown,
  OnModuleInit,
  ServiceUnavailableException,
} from '@nestjs/common';
import { createClient } from '@redis/client';
import { env } from './common';

export const otpLifetimeSeconds = 300;
export type OtpPurpose = 'register' | 'reset' | 'store';
export type OtpChallenge = { id: string; digest: string } & (
  | { purpose: 'register'; name: string; password: string }
  | { purpose: 'store'; accountId: string }
  | { purpose: 'reset'; accountId: string; passwordRevision: number }
);

// Redis time gives every Identity instance the same sliding windows.
const issueScript = `
  local time = redis.call('TIME')
  local now = tonumber(time[1]) * 1000 + math.floor(tonumber(time[2]) / 1000)
  local hour = 3600000
  for i = 1, 2 do
    redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', now - hour)
  end

  if redis.call('ZCARD', KEYS[1]) >= 5 or redis.call('ZCARD', KEYS[2]) >= 20
    or redis.call('ZCOUNT', KEYS[1], '(' .. (now - 60000), '+inf') > 0 then
    return 0
  end

  for i = 1, 2 do
    redis.call('ZADD', KEYS[i], now, ARGV[1])
    redis.call('PEXPIRE', KEYS[i], hour)
  end
  if ARGV[2] ~= '' then
    redis.call('SET', KEYS[3], ARGV[2], 'EX', ARGV[3])
  end
  return 1
`;

// Match the challenge ID again to guard against resends and parallel verification.
const finishScript = `
  local raw = redis.call('GET', KEYS[1])
  if not raw then return 0 end
  local challenge = cjson.decode(raw)
  if challenge.id ~= ARGV[1] then return 0 end

  if ARGV[2] == 'consume' then
    return redis.call('DEL', KEYS[1])
  end

  challenge.attempts = challenge.attempts + 1
  if challenge.attempts >= 5 then
    redis.call('DEL', KEYS[1])
  else
    redis.call('SET', KEYS[1], cjson.encode(challenge), 'KEEPTTL')
  end
  return 0
`;

@Injectable()
export class OtpStore implements OnModuleInit, OnApplicationShutdown {
  private readonly logger = new Logger(OtpStore.name);
  private readonly prefix = env.OTP_REDIS_PREFIX || 'defect:otp:';
  private readonly client = createClient({
    url: env.OTP_REDIS_URL || 'redis://127.0.0.1:16379',
    socket: { connectTimeout: 2000 },
    commandOptions: { timeout: 2000 },
    disableOfflineQueue: true,
  });

  onModuleInit() {
    let disconnected = false;
    this.client.on('error', () => {
      if (!disconnected) this.logger.warn('OTP Redis connection unavailable');
      disconnected = true;
    });
    this.client.on('ready', () => {
      disconnected = false;
    });
    void this.client.connect().catch(() => {});
  }

  onApplicationShutdown() {
    if (this.client.isOpen) this.client.destroy();
  }

  async ready() {
    await this.run(() => this.client.ping());
  }

  async issue(
    email: string,
    ip: string,
    purpose: OtpPurpose,
    id: string,
    challenge: OtpChallenge | null,
  ) {
    const result = await this.run(() =>
      this.client.eval(issueScript, {
        keys: [
          this.prefix + 'sends:email:' + email,
          this.prefix + 'sends:ip:' + ip,
          this.challengeKey(email, purpose),
        ],
        arguments: [
          id,
          challenge ? JSON.stringify({ ...challenge, attempts: 0 }) : '',
          String(otpLifetimeSeconds),
        ],
      }),
    );
    return result === 1;
  }

  async get(email: string, purpose: OtpPurpose): Promise<OtpChallenge | null> {
    const raw = await this.run(() =>
      this.client.get(this.challengeKey(email, purpose)),
    );
    return raw === null ? null : JSON.parse(raw);
  }

  async finish(
    email: string,
    purpose: OtpPurpose,
    id: string,
    consume: boolean,
  ) {
    const result = await this.run(() =>
      this.client.eval(finishScript, {
        keys: [this.challengeKey(email, purpose)],
        arguments: [id, consume ? 'consume' : 'reject'],
      }),
    );
    return result === 1;
  }

  private challengeKey(email: string, purpose: OtpPurpose) {
    return this.prefix + 'challenge:' + purpose + ':' + email;
  }

  private async run<T>(operation: () => Promise<T>) {
    try {
      return await operation();
    } catch {
      throw new ServiceUnavailableException(
        'Dịch vụ xác minh mã tạm thời không khả dụng.',
      );
    }
  }
}
