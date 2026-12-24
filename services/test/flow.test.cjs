const { test } = require('node:test'),
  assert = require('node:assert/strict');
const { fork } = require('node:child_process'),
  { randomUUID, randomBytes } = require('node:crypto');
const { createServer } = require('node:http');
const { setTimeout: wait } = require('node:timers/promises');
const { Client } = require('pg');
const { createClient } = require('@redis/client');
const { Kafka, logLevel } = require('kafkajs');
const { xlsx } = require('./knowledge-fixtures.cjs');
process.loadEnvFile('.env');
const pass = randomBytes(16).toString('hex');
const email = (name) => name + '@defect.test';
const schema = 'test_' + randomBytes(9).toString('hex');
const base = 'http://127.0.0.1:19380';
const intakeBase = 'http://127.0.0.1:19389';
function intakeApi(path, token, data, status, method) {
  return call(path, token, data, status, method, intakeBase);
}
const services = ['identity', 'store', 'inspection', 'gateway'];
const env = {
  ...process.env,
  PGOPTIONS: '-c search_path=' + schema,
  ADMIN_EMAIL: email('admin'),
  GOOGLE_SERVER_CLIENT_ID: 'defect-test-client',
  BREVO_MAIL_API_KEY: 'mock',
  BREVO_SENDER_EMAIL: email('mock'),
  INTERNAL_KEY: pass,
  OTP_KEY: pass,
  OTP_REDIS_PREFIX: schema + ':otp:',
  PHONE_URL: 'http://127.0.0.1:19384',
  KEYBOARD_URL: 'http://127.0.0.1:19385',
  FCM_ENABLED: 'false',
  NOTIFICATION_KAFKA_TOPIC: 'defect.notifications.' + schema,
  NOTIFICATION_KAFKA_GROUP: 'defect-inbox-' + schema,
};
services.forEach(
  (n, i) => (env[n.toUpperCase() + '_URL'] = 'http://127.0.0.1:' + (19381 + i)),
);
// The test process runs the push dispatcher with a mock FCM sender and the
// same real authorization services as the Inspection child process.
Object.assign(process.env, {
  IDENTITY_URL: env.IDENTITY_URL,
  STORE_URL: env.STORE_URL,
  INTERNAL_KEY: env.INTERNAL_KEY,
});
const codes = {};
let pauseAnalysis;
function mock(port, phone) {
  return createServer(async (req, res) => {
    const id = randomUUID();
    const path = phone
      ? '/api/damage-assets/' + id + '/source.png'
      : '/api/keyboard-inspections/' + id + '/assets/source.png';
    if (req.url === '/health') return res.end('{"status":"ready"}');
    if (req.method === 'GET') {
      res.setHeader('Content-Type', 'image/png');
      return res.end('image');
    }
    let reference;
    if (!phone && req.headers['content-type'] === 'application/json') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const pair = JSON.parse(body);
      if (pair.image === '/9j/AA==' && pair.reference === '/9j/AQ==') {
        reference = path.replace('source.png', 'reference.png');
      }
    } else {
      req.resume();
    }
    if (pauseAnalysis) {
      const pause = pauseAnalysis;
      pauseAnalysis = null;
      await pause();
    }
    const extra = phone
      ? { scanId: id, severity: { needs_review: true }, damage: {} }
      : { inspectionId: id, keyboard: {}, summary: { needsReview: false } };
    res.end(
      JSON.stringify({
        ...extra,
        sourceImage: { url: path },
        displayImage: { url: path },
        assets: {
          source: path,
          ...(reference ? { referenceImage: reference } : {}),
        },
        status: phone ? 'estimated' : 'completed',
      }),
    );
  }).listen(port, '127.0.0.1');
}
async function call(path, token, data, status, method, origin = base) {
  const form = data instanceof FormData;
  const r = await fetch(origin + '/api/' + path, {
    method: method || (data ? 'POST' : 'GET'),
    headers: {
      ...(!form ? { 'content-type': 'application/json' } : {}),
      ...(token ? { authorization: 'Bearer ' + token } : {}),
    },
    body: data ? (form ? data : JSON.stringify(data)) : undefined,
    signal: AbortSignal.timeout(6000),
  });
  if (status) assert.equal(r.status, status, path + ' returned ' + r.status);
  else assert(r.ok, path + ' returned ' + r.status);
  return r.headers.get('content-type')?.includes('json') ? r.json() : r.text();
}
function login(name, password = pass, api = call) {
  return api('auth/login', null, { email: email(name), password }).then(
    (r) => r.token,
  );
}
async function eventually(check, message) {
  for (let attempt = 0; attempt < 100; attempt++) {
    if (await check()) return;
    await wait(100);
  }
  assert.fail(message);
}
test('Defect gateway and three services with isolated Postgres and Redis data', async (t) => {
  const children = [],
    clients = {},
    workers = [mock(19384, true), mock(19385, false)];
  const redis = createClient({
    url: env.OTP_REDIS_URL || 'redis://127.0.0.1:16379',
    socket: { reconnectStrategy: false },
    disableOfflineQueue: true,
  });
  redis.on('error', (error) => console.error('OTP test Redis', error.name));
  const kafka = new Kafka({
    clientId: 'defect-flow-test',
    brokers: (env.KAFKA_BROKERS || '127.0.0.1:19094').split(','),
    logLevel: logLevel.NOTHING,
  });
  const kafkaAdmin = kafka.admin();
  const topic = env.NOTIFICATION_KAFKA_TOPIC;
  const groupId = env.NOTIFICATION_KAFKA_GROUP;
  let createdTopic = false;
  t.after(async () => {
    for (const child of children) child.kill();
    for (const server of workers) server.close();
    for (const db of Object.values(clients)) {
      await db.query('drop schema ' + schema + ' cascade');
      await db.end();
    }
    if (createdTopic) await kafkaAdmin.deleteTopics({ topics: [topic] });
    await kafkaAdmin.disconnect();
    if (redis.isReady) {
      try {
        for await (const keys of redis.scanIterator({ MATCH: env.OTP_REDIS_PREFIX + '*' })) {
          if (keys.length) await redis.del(keys);
        }
      } finally {
        await redis.close();
      }
    }
  });
  await redis.connect();
  await kafkaAdmin.connect();
  createdTopic = await kafkaAdmin.createTopics({ topics: [{ topic, numPartitions: 3 }] });
  const delivered = () => eventually(async () => (
    await clients.inspection.query(
      'select 1 from notification_outbox where consumed_at is null or published_at is null limit 1',
    )
  ).rowCount === 0, 'Notification did not pass through Kafka');
  for (const [i, name] of services.entries()) {
    if (name !== 'gateway') {
      const db = new Client({
        host: '127.0.0.1',
        port: 15471 + i,
        user: name,
        database: name,
        password: env[name.toUpperCase() + '_PASSWORD'],
      });
      await db.connect();
      await db.query('create schema ' + schema);
      await db.query('set search_path to ' + schema);
      clients[name] = db;
    }
    const p = fork('dist/main.js', [name], {
      env: { ...env, PORT: String(i === 3 ? 19380 : 19381 + i) },
      execArgv: i === 0 ? ['--require', './test/mail.cjs'] : [],
      stdio: ['ignore', 'ignore', 'inherit', 'ipc'],
    });
    children.push(p);
    p.on('message', (m) => (codes[m.email] = m.code));
  }
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(base + '/api/health')).ok) break;
    } catch {}
    await wait(150);
  }
  assert.equal((await call('health')).status, 'UP');
  // Run the intake suite on another gateway so both suites exercise the
  // production request limit independently.
  const intakeGateway = fork('dist/main.js', ['gateway'], {
    env: { ...env, PORT: '19389' },
    stdio: ['ignore', 'ignore', 'inherit', 'ipc'],
  });
  children.push(intakeGateway);
  for (let i = 0; i < 40; i++) {
    if (intakeGateway.exitCode !== null)
      throw Error('Intake test gateway failed to start');
    try {
      if ((await fetch(intakeBase + '/api/health')).ok) break;
    } catch {}
    await wait(100);
  }
  assert.equal((await intakeApi('health')).status, 'UP');
  await call('me/store', null, null, 401);
  await call('internal/find', null, {}, 404);
  const users = {};
  await t.test(
    'register, OTP retry, replay, pending state, reset guard',
    async () => {
      for (const name of ['admin', 'a', 'b', 'one', 'two', 'race', 'reset']) {
        const body = { name, email: email(name), password: pass };
        const { id } = await call('auth/register', null, body);
        if (name === 'a') {
          await call('auth/resend-otp', null, body, 429);
          await call(
            'auth/verify-otp',
            null,
            { ...body, id, code: 'xxxxxx' },
            400,
          );
        }
        const verification = {
          email: body.email,
          id,
          code: codes[body.email],
        };
        if (name === 'race') {
          const verify = () => fetch(base + '/api/auth/verify-otp', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify(verification),
            signal: AbortSignal.timeout(6000),
          });
          const responses = await Promise.all([verify(), verify()]);
          assert.deepEqual(responses.map((response) => response.status).sort(), [201, 400]);
          await Promise.all(responses.map((response) => response.body?.cancel()));
        } else {
          await call('auth/verify-otp', null, verification);
        }
        await call(
          'auth/verify-otp',
          null,
          verification,
          400,
        );
        users[name] = await login(name);
      }
      assert.equal((await call('me/store', users.one)).store, null);
      await call('overview', users.one, null, 403);
    },
  );
  await t.test('OTP attempt limit and expiry', async () => {
    for (const name of ['locked', 'expired']) {
      const body = { email: email(name), name, password: pass };
      const { id } = await call('auth/register', null, body);
      if (name === 'locked') {
        for (let i = 0; i < 5; i++)
          await call(
            'auth/verify-otp',
            null,
            { email: body.email, id, code: 'xxxxxx' },
            400,
          );
      } else {
        const key = env.OTP_REDIS_PREFIX + 'challenge:register:' + body.email;
        assert((await redis.ttl(key)) > 0);
        await redis.expire(key, 0);
      }
      await call(
        'auth/verify-otp',
        null,
        { email: body.email, id, code: codes[body.email] },
        400,
      );
    }
  });
  const { admin, a, b, one, two } = users;
  let A, B, staff;
  await t.test(
    'only admin creates, atomic first owner, one active membership',
    async () => {
      const body = { name: 'Cửa hàng A', email: email('a') };
      await call('platform/stores', a, body, 403);
      A = (await call('platform/stores', admin, body)).id;
      await call('platform/stores', admin, body, 409);
      await call(
        'platform/stores',
        admin,
        { ...body, email: email('missing') },
        400,
      );
      B = (
        await call('platform/stores', admin, {
          ...body,
          name: 'B',
          email: email('b'),
        })
      ).id;
      assert.equal((await call('platform/stores', admin)).length, 2);
      const add = (token, id, name, status) =>
        call(
          'stores/' + id + '/members',
          token,
          { email: email(name) },
          status,
        );
      await add(a, A, 'one');
      await add(a, A, 'two');
      await add(b, B, 'one', 409);
      await add(one, A, 'race', 403);
      const results = await Promise.allSettled([
        add(a, A, 'race'),
        add(b, B, 'race'),
      ]);
      assert.equal(results.filter((r) => r.status === 'fulfilled').length, 1);
      assert.equal(
        (
          await clients.store.query(
            'select count(*)::int n from ' +
              schema +
              ".members where email='race@defect.test' and active",
          )
        ).rows[0].n,
        1,
      );
      staff = (await call('stores/' + A + '/members', a)).find(
        (x) => x.email === email('one'),
      ).account;
      await call('stores/' + A + '/members', two, null, 403);
      await call('stores/' + A + '/audit', b, null, 403);
    },
  );
  let taskId;
  await t.test(
    'owner assigns and reassigns work; reads and writes follow membership',
    async () => {
      const second = (await call('auth/me', two)).id;
      const body = {
        device: 'Bàn phím thử',
        kind: 'keyboard',
        assignee: staff,
        priority: 'high',
        scheduled: '2027-01-12T02:00:00Z',
        due: '2027-01-12T09:00:00Z',
      };
      const created = await call('tasks', a, { ...body, store: B });
      taskId = created.id;
      const taskPath = 'tasks/' + taskId;
      assert.equal(created.store, A);
      assert.equal(created.status, 'assigned');
      for (const token of [a, one]) {
        assert.equal((await call('tasks', token))[0].id, taskId);
        assert.equal((await call(taskPath, token)).assignee, staff);
      }
      for (const token of [two, b]) {
        assert.deepEqual(await call('tasks', token), []);
        await call(taskPath, token, null, 404);
      }
      for (const token of [one, two, admin]) {
        await call('tasks', token, body, 403);
        await call(taskPath, token, { ...body, version: 1 }, 403, 'PATCH');
      }
      await call('tasks', null, null, 401);
      await call('tasks', users.reset, null, 403);
      await call('tasks', b, body, 400);
      await call(
        'tasks',
        a,
        { ...body, assignee: (await call('auth/me', a)).id },
        400,
      );
      await call('tasks', a, { ...body, due: '2027-01-11T00:00:00Z' }, 400);
      const edit = { ...body, version: 1, assignee: second };
      await call(taskPath, a, edit, 200, 'PATCH');
      await call(taskPath, a, edit, 409, 'PATCH');
      assert.deepEqual(await call('tasks', one), []);
      await call(taskPath, one, null, 404);
      assert.equal((await call(taskPath, two)).version, 2);
      const restored = await call(
        taskPath,
        a,
        { ...body, version: 2 },
        200,
        'PATCH',
      );
      assert.equal(restored.assignee, staff);
      assert.equal(
        (
          await clients.inspection.query(
            'select number from inspection_rounds where task=$1 order by number',
            [taskId],
          )
        ).rowCount,
        3,
      );
    },
  );
  await t.test('owner contact update and staff restrictions', async () => {
    await call('stores/' + A, two, { name: 'other' }, 403, 'PATCH');
    await call('stores/' + A, a, { name: 'A', contact: '0987' }, 200, 'PATCH');
    assert.equal((await call('me/store', one)).store.contact, '0987');
    await call('auth/me', one, { name: 'Đức' }, 404, 'PATCH');
    await clients.store.query(
      'update members set email=$1 where store=$2 and account=$3',
      [email('legacy-one'), A, staff],
    );
    const profile = (await call('stores/' + A + '/members', a)).find(
      (m) => m.account === staff,
    );
    assert.equal(profile.name, 'one');
    assert.equal(profile.email, email('one'));
    await clients.store.query(
      'update members set email=$1 where store=$2 and account=$3',
      [email('one'), A, staff],
    );
  });

  await t.test('Excel imports can be moved, rescheduled, and removed while preserving price history', async () => {
    const path = 'stores/' + A + '/knowledge/';
    const group = await intakeApi(path + 'price-groups', a, { title: 'Bảng giá pin' });
    const groupPath = path + 'price-groups/' + group.id;
    const renamed = await intakeApi(groupPath, a, { title: 'Thay pin' }, 200, 'PATCH');
    assert.equal(renamed.title, 'Thay pin');
    await intakeApi(path + 'price-groups', one, null, 403);
    const day = (offset) => new Date(Date.now() + (offset * 24 + 7) * 3600_000)
      .toISOString().slice(0, 10);
    const form = async (offset, amount = 450000) => {
      const data = new FormData();
      data.set('file', new Blob([await xlsx([
        ['IPHONE_13', 'THAY_PIN', 'LOAI_A', amount, 100000],
      ])]), 'prices.xlsx');
      data.set('effectiveFrom', day(offset));
      return data;
    };
    await intakeApi('stores/' + B + '/knowledge/price-groups/' + group.id + '/imports', b, await form(0), 404);
    const legacy = await intakeApi(path + 'price-imports', a, await form(0));
    const legacyPath = path + 'price-imports/' + legacy.id;
    await intakeApi(legacyPath + '/apply', a, {});
    await intakeApi(legacyPath + '/group', one, { groupId: group.id }, 403, 'PATCH');
    await intakeApi(
      'stores/' + B + '/knowledge/price-imports/' + legacy.id + '/group',
      b, { groupId: group.id }, 404, 'PATCH',
    );
    await intakeApi(legacyPath + '/group', a, { groupId: group.id }, 200, 'PATCH');
    assert.equal((await intakeApi(legacyPath, a)).group_id, group.id);
    await intakeApi(legacyPath + '/group', a, { groupId: null }, 200, 'PATCH');
    const scheduled = await intakeApi(groupPath + '/imports', a, await form(2, 500000));
    const futurePath = path + 'price-imports/' + scheduled.id;
    assert.equal(scheduled.group_id, group.id);
    await intakeApi(futurePath + '/apply', a, { expectedEffectiveFrom: day(2) });
    await intakeApi(futurePath, a, { effectiveFrom: day(3) }, 200, 'PATCH');
    const priceAt = async (offset) => (
      await intakeApi(path + 'ask', a, {
        mode: 'price', question: 'Giá thay pin iPhone 13 loại A',
        selection: { device: 'IPHONE_13', service: 'THAY_PIN', grade: 'LOAI_A' },
        asOf: day(offset),
      })
    ).price.quote?.partVnd;
    assert.equal(await priceAt(2), 450000);
    assert.equal(await priceAt(3), 500000);
    await intakeApi(futurePath, a, { effectiveFrom: day(0) }, 409, 'PATCH');

    const draft = await intakeApi(groupPath + '/imports', a, await form(2, 520000));
    assert.equal(draft.errors.length, 1);
    const draftPath = path + 'price-imports/' + draft.id;
    const revised = await intakeApi(draftPath, a, { effectiveFrom: day(4) }, 200, 'PATCH');
    assert.equal(revised.errors.length, 0);
    await intakeApi(draftPath + '/apply', a, { expectedEffectiveFrom: day(2) }, 409);
    await intakeApi(draftPath, a, null, 200, 'DELETE');
    await intakeApi(draftPath, a, null, 404);
    const pending = await intakeApi(groupPath + '/imports', a, await form(5));
    const forGroup = await intakeApi(path + 'price-imports?group=' + group.id, a);
    assert.deepEqual(forGroup.map((item) => item.id), [pending.id, scheduled.id]);
    await intakeApi(groupPath, a, null, 200, 'DELETE');
    assert.deepEqual(await intakeApi(path + 'price-groups', a), []);
    await intakeApi(path + 'price-imports/' + pending.id, a, null, 404);
    assert.equal((await intakeApi(futurePath, a)).group_id, null);
    assert.equal(await priceAt(3), 500000);
    const replacement = await intakeApi(path + 'price-imports', a, await form(5, 570000));
    await intakeApi(path + 'price-imports/' + replacement.id + '/apply', a, {});
    await intakeApi(futurePath, a, { expectedEffectiveFrom: day(2) }, 409, 'DELETE');
    await intakeApi(futurePath, a, { expectedEffectiveFrom: day(3) }, 200, 'DELETE');
    await intakeApi(futurePath + '/apply', a, {}, 404);
    assert.equal(await priceAt(3), 450000);
    assert.equal(await priceAt(5), 570000);
    // Backdate the fixture to verify that removing it preserves yesterday's price.
    await clients.store.query(
      'update repair_price_items set effective_from=$2 where import_id=$1',
      [legacy.id, day(-1)],
    );
    await clients.store.query(
      'update repair_price_imports set effective_from=$2 where id=$1',
      [legacy.id, day(-1)],
    );
    await intakeApi(legacyPath, a, null, 200, 'DELETE');
    assert.equal(await priceAt(-1), 450000);
    assert.equal(await priceAt(0), undefined);
    assert.equal(await priceAt(5), 570000);
    assert.deepEqual(
      (await intakeApi(path + 'price-imports?group=ungrouped', a)).map((item) => item.id),
      [replacement.id],
    );
  });

  await t.test(
    'Google verified identity creates a waiting account and preserves membership',
    async () => {
      assert.equal(
        (await call('auth/providers')).google.serverClientId,
        'defect-test-client',
      );
      await call('auth/google', null, { idToken: 'invalid-token' }, 401);
      await call(
        'auth/google',
        null,
        { idToken: 'unverified.test.signature' },
        401,
      );
      await call(
        'auth/google',
        null,
        { idToken: 'foreign-existing.test.signature' },
        409,
      );
      const first = await call('auth/google', null, {
        idToken: 'valid-new.test.signature',
      });
      const again = await call('auth/google', null, {
        idToken: 'valid-new.test.signature',
      });
      assert.equal(first.user.id, again.user.id);
      assert.equal((await call('me/store', first.token)).store, null);
      await call(
        'auth/login',
        null,
        { email: first.user.email, password: pass },
        401,
      );
      const ownerGoogle = await call('auth/google', null, {
        idToken: 'valid-existing.test.signature',
      });
      assert.equal((await call('me/store', ownerGoogle.token)).store.id, A);
      assert.equal(
        (await call('me/store', ownerGoogle.token)).store.role,
        'owner',
      );
      assert.equal(ownerGoogle.user.id, (await call('auth/me', a)).id);
      await call('auth/logout', first.token, {});
      await call('auth/me', first.token, null, 401);
      await call('auth/logout', again.token, {});
      await call('auth/logout', ownerGoogle.token, {});
    },
  );
  const assets = [];
  for (const phone of [true, false])
    await t.test(
      (phone ? 'phone' : 'keyboard') +
        ' owner visibility and direct access isolation',
      async () => {
        const form = new FormData();
        form.append(
          'image',
          new Blob([Buffer.from([255, 216, 255, 0])]),
          'x.jpg',
        );
        form.append('surface', 'front');
        if (!phone) {
          form.append(
            'reference',
            new Blob([Buffer.from([255, 216, 255, 1])]),
            'reference.jpg',
          );
        }
        const upload = phone ? 'detections' : 'keyboard-inspections',
          list = phone ? 'scans' : 'keyboard-inspections';
        const r = await call(upload, one, form);
        const path = list + '/' + (r.scanId || r.inspectionId),
          asset = r.sourceImage.url.slice(5);
        assets.push(asset);
        const reference = r.assets.referenceImage?.slice(5);
        if (!phone)
          assert(
            reference,
            'Worker received the separate target and reference images',
          );
        for (const token of [one, a]) {
          assert.equal((await call(list, token)).totalElements, 1);
          await call(path, token);
          assert.equal(await call(asset, token), 'image');
          if (reference) assert.equal(await call(reference, token), 'image');
        }
        for (const token of [two, b]) {
          assert.equal((await call(list, token)).totalElements, 0);
          await call(path, token, null, 404);
          await call(asset, token, null, 404);
          if (reference) await call(reference, token, null, 404);
        }
        await call(asset, admin, null, 403);
        await call(asset, null, null, 401);
        if (phone) {
          const dates = await call('scans/dates', a);
          assert.equal(dates[0].scanCount, 1);
          assert.equal(
            (await call('scans/sessions?date=' + dates[0].date, a))[0].frontScan
              .scanId,
            r.scanId,
          );
          assert.deepEqual(await call('scans/dates', two), []);
        }
      },
    );
  await t.test(
    'task rounds isolate AI results, including reassignment during inference',
    async () => {
      const second = (await call('auth/me', two)).id;
      const session = randomUUID();
      const upload = (kind, token, round, surface = 'front', status = 200) => {
        const data = new FormData();
        data.append(
          'image',
          new Blob([Buffer.from([255, 216, 255, 0])]),
          'test.jpg',
        );
        data.append('roundId', round);
        data.append('surface', surface);
        data.append('sessionId', session);
        return call(
          kind === 'phone' ? 'detections' : 'keyboard-inspections',
          token,
          data,
          status,
        );
      };
      for (const kind of ['keyboard', 'phone']) {
        const task = await call('tasks', a, {
          device: 'Thiết bị thử',
          kind,
          priority: 'normal',
          assignee: staff,
          scheduled: '2027-01-12T02:00:00Z',
          due: '2027-01-12T09:00:00Z',
        });
        const path = 'tasks/' + task.id,
          round = (await call(path, one)).roundId;
        await upload(kind, one, round, 'front', 403);
        await call(path + '/start', a, { roundId: round }, 403);
        await call(path + '/start', one, { roundId: round });
        await upload(
          kind === 'phone' ? 'keyboard' : 'phone',
          one,
          round,
          'front',
          403,
        );
        const result = await upload(kind, one, round);
        if (kind === 'phone') await upload(kind, one, round, 'back');
        const detail = await call(path, a);
        assert.equal(detail.status, 'in_progress');
        assert.equal(detail.results.length, kind === 'phone' ? 2 : 1);
        assert.ok(
          detail.results.every((r) => r.sessionId === session && r.round === 1),
        );
        const read =
          (kind === 'phone' ? 'scans/' : 'keyboard-inspections/') +
          (result.scanId || result.inspectionId);
        const asset = result.displayImage.url.slice(5);
        assert.equal(await call(asset, one), 'image');
        let release, markEntered;
        const entered = new Promise((resolve) => {
          markEntered = resolve;
        });
        const resume = new Promise((resolve) => {
          release = resolve;
        });
        pauseAnalysis = () => {
          markEntered();
          return resume;
        };
        const pending = upload(kind, one, round, 'front', 403);
        try {
          await Promise.race([
            entered,
            pending.then(() => {
              throw Error('Worker not reached');
            }),
          ]);
          const changed = await call(
            path,
            a,
            { ...detail, assignee: second },
            200,
            'PATCH',
          );
          assert.equal(changed.status, 'assigned');
          await call(path, one, null, 404);
          const next = await call(path, two);
          assert.notEqual(next.roundId, round);
          assert.deepEqual(next.results, []);
          for (const token of [one, two, b]) {
            await call(read, token, null, 404);
            await call(asset, token, null, 404);
          }
          assert.ok(
            !(await call('overview', one)).recent.some(
              (r) => r.id === detail.results[0].id,
            ),
          );
          assert.equal(await call(asset, a), 'image');
          if (kind === 'phone') {
            // Even returning to the same person does not revive an old round.
            await call(path, a, { ...changed, assignee: staff }, 200, 'PATCH');
            const again = await call(path, one);
            await call(path + '/start', one, { roundId: again.roundId });
          } else {
            await call(path + '/start', two, { roundId: next.roundId });
            await upload(kind, two, next.roundId);
            assert.equal((await call(path, two)).results.length, 1);
          }
        } finally {
          release();
          await pending;
        }
        const saved = await clients.inspection.query(
          'select count(*)::int as n from inspections where round_id=$1',
          [round],
        );
        assert.equal(saved.rows[0].n, detail.results.length);
      }
    },
  );
  await t.test(
    'immutable submissions, owner decisions and fresh evidence on rework',
    async () => {
      // This scenario has its own gateway and rate-limit window, with the same isolated services.
      const origin = 'http://127.0.0.1:19386';
      const gateway = fork('dist/main.js', ['gateway'], {
        env: { ...env, PORT: '19386' },
        stdio: ['ignore', 'ignore', 'inherit', 'ipc'],
      });
      children.push(gateway);
      for (let attempt = 0; attempt < 80; attempt++) {
        if (gateway.exitCode !== null)
          throw Error('Review test gateway failed to start');
        try {
          if ((await fetch(origin + '/api/health')).ok) break;
        } catch {}
        await wait(100);
      }
      const reviewApi = (path, token, data, status, method) =>
        call(path, token, data, status, method, origin);
      const baseTask = {
        device: 'Kiểm tra bàn giao',
        priority: 'normal',
        assignee: staff,
        scheduled: '2027-01-12T02:00:00Z',
        due: '2027-01-12T09:00:00Z',
      };
      for (const kind of ['phone', 'keyboard']) {
        const path =
          'tasks/' + (await reviewApi('tasks', a, { ...baseTask, kind })).id;
        const start = async () => {
          const { roundId } = await reviewApi(path, one);
          await reviewApi(path + '/start', one, { roundId });
          return reviewApi(path, one);
        };
        const upload = async (roundId, surface, batch, status = 200) => {
          const form = new FormData();
          form.append('roundId', roundId);
          form.append('sessionId', batch);
          form.append('surface', surface);
          form.append(
            'image',
            new Blob([Buffer.from([255, 216, 255, 0])]),
            'fixture.jpg',
          );
          const r = await reviewApi(
            kind === 'phone' ? 'detections' : 'keyboard-inspections',
            one,
            form,
            status,
          );
          return r.scanId || r.inspectionId;
        };
        const current = await start(),
          session = randomUUID();
        const first = await upload(current.roundId, 'front', session);
        const submit = {
          roundId: current.roundId,
          version: current.version,
          action: 'submit',
          conclusion: 'defect',
          note: 'Trầy ở mép trái',
          imageIds: [first],
        };
        const actions = path + '/actions';
        if (kind === 'phone') {
          await reviewApi(actions, one, submit, 400);
          const wrong = await upload(current.roundId, 'back', randomUUID());
          await reviewApi(
            actions,
            one,
            { ...submit, imageIds: [first, wrong] },
            400,
          );
          submit.imageIds.push(await upload(current.roundId, 'back', session));
        }
        await reviewApi(actions, two, submit, 404);
        await reviewApi(actions, a, submit, 403);
        await reviewApi(actions, one, { ...submit, note: ' ' }, 400);
        await reviewApi(
          actions,
          one,
          { ...submit, imageIds: submit.imageIds.map(() => randomUUID()) },
          400,
        );
        const invalid = await upload(current.roundId, 'front', session);
        await clients.inspection.query(
          "update inspections set result=jsonb_set(result,'{status}',to_jsonb('insufficient_evidence'::text)) where id=$1",
          [invalid],
        );
        await reviewApi(
          actions,
          one,
          { ...submit, imageIds: [invalid, ...submit.imageIds.slice(1)] },
          400,
        );
        let release, markEntered;
        const entered = new Promise((r) => (markEntered = r)),
          resume = new Promise((r) => (release = r));
        pauseAnalysis = () => {
          markEntered();
          return resume;
        };
        const late = upload(current.roundId, 'front', session, 403);
        try {
          await Promise.race([
            entered,
            late.then(() => {
              throw Error('Expected a pending worker');
            }),
          ]);
          await reviewApi(actions, one, submit);
        } finally {
          release();
          await late;
        }
        await reviewApi(actions, one, submit, 409);
        const pending = await reviewApi(path, a),
          review = {
            roundId: current.roundId,
            version: pending.version,
            action: 'rework',
            reason: 'Chụp lại dưới ánh sáng đều.',
          };
        assert.equal(pending.status, 'pending_review');
        await delivered();
        const ownerInbox = (await reviewApi('notifications', a)).items;
        assert.ok(
          ownerInbox.some(
            (n) => n.task === pending.id && n.kind === 'submitted',
          ),
        );
        const saved = pending.submissions[0];
        assert.deepEqual(
          saved.imageIds.slice().sort(),
          submit.imageIds.slice().sort(),
        );
        await reviewApi(actions, one, review, 403);
        await reviewApi(actions, b, review, 404);
        await reviewApi(actions, admin, review, 403);
        await reviewApi(actions, a, { ...review, reason: '  ' }, 400);
        await reviewApi(actions, a, review);
        await reviewApi(actions, a, { ...review, action: 'approve' }, 409);
        const next = await start(),
          nextSubmission = {
            ...submit,
            version: next.version,
            roundId: next.roundId,
            conclusion: 'no_defect',
            note: 'Đã đối chiếu ảnh mới',
          };
        await reviewApi(actions, one, nextSubmission, 400);
        const batch = randomUUID();
        const ids = [await upload(next.roundId, 'front', batch)];
        if (kind === 'phone')
          ids.push(await upload(next.roundId, 'back', batch));
        await reviewApi(actions, one, { ...nextSubmission, imageIds: ids });
        const before = await reviewApi(path, a),
          approve = {
            action: 'approve',
            version: before.version,
            roundId: next.roundId,
          };
        if (kind === 'phone') {
          const member = 'stores/' + A + '/members/' + staff;
          await reviewApi(member, a, { action: 'revoke' }, 200, 'PATCH');
          await reviewApi(path, one, null, 403);
        }
        const decisions = await Promise.allSettled([
          reviewApi(actions, a, approve),
          reviewApi(actions, a, approve),
        ]);
        assert.equal(
          decisions.filter((r) => r.status === 'fulfilled').length,
          1,
        );
        if (kind === 'phone')
          await reviewApi(
            'stores/' + A + '/members/' + staff,
            a,
            { action: 'restore' },
            200,
            'PATCH',
          );
        const final = await reviewApi(path, one);
        assert.equal(final.status, 'completed');
        assert.deepEqual(
          final.submissions.map((s) => s.decision),
          ['approve', 'rework'],
        );
        await delivered();
        assert.ok(
          (await reviewApi('notifications', one)).items.some(
            (n) => n.task === final.id && n.kind === 'approved',
          ),
        );
        assert.ok(
          !(await reviewApi('notifications', a)).items.some(
            (n) => n.task === final.id && n.kind === 'submitted',
          ),
        );
        const prior = final.submissions[1];
        for (const key of [
          'roundId',
          'round',
          'author',
          'submitted',
          'note',
          'conclusion',
          'imageIds',
        ])
          assert.deepEqual(prior[key], saved[key]);
        assert.equal(prior.reason, review.reason);
        await reviewApi(path + '/start', one, { roundId: next.roundId }, 409);
      }
    },
  );
  await t.test(
    'weekly calendar and personal reminders follow the active schedule',
    async () => {
      const api = (p, token, data, status, method) =>
        call(p, token, data, status, method, 'http://127.0.0.1:19386');
      const scan = require('../dist/notifications').scanReminders;
      const second = (await api('auth/me', two)).id;
      const time = (minutes) =>
        new Date(Date.now() + minutes * 60000).toISOString();
      const make = (scheduled, due) =>
        api('tasks', a, {
          device: 'Lịch tuần',
          kind: 'phone',
          priority: 'normal',
          assignee: staff,
          scheduled,
          due,
        });
      // Midnight Monday in Vietnam is Sunday 17:00 UTC.
      let task = await make('2027-01-10T16:59:00Z', '2027-01-10T17:05:00Z');
      const path = 'tasks/' + task.id;
      const edit = async (patch) =>
        (task = await api(path, a, { ...task, ...patch }, 200, 'PATCH'));
      const week = 'tasks?week=2027-01-11';
      for (const token of [a, one])
        assert.ok((await api(week, token)).some((r) => r.id === task.id));
      for (const token of [two, b])
        assert.ok(!(await api(week, token)).some((r) => r.id === task.id));
      await api('tasks?week=2027-01-12', one, null, 400);
      await api(week, admin, null, 403);
      await edit({
        scheduled: '2027-01-17T17:00:00Z',
        due: '2027-01-17T18:00:00Z',
      });
      assert.ok(!(await api(week, a)).some((r) => r.id === task.id));
      const notices = async (token) =>
        (await api('notifications', token)).items.filter(
          (n) => n.task === task.id,
        );
      const kinds = async (token) =>
        (await notices(token)).map((n) => n.kind).sort();
      const deliveredKinds = async (token) => {
        await delivered();
        return kinds(token);
      };
      await edit({ scheduled: time(-90), due: time(20) });
      await scan(clients.inspection);
      await scan(clients.inspection);
      assert.deepEqual(await deliveredKinds(one), ['due_soon', 'rescheduled']);
      const soon = (await notices(one)).find((n) => n.kind === 'due_soon');
      for (const token of [two, b, a])
        await api('notifications/' + soon.id, token, {}, 404, 'PATCH');
      await api('notifications', admin, null, 403);
      await api('notifications', null, null, 401);
      const before = (await api('notifications?summary=1', one)).unread;
      for (let i = 0; i < 2; i++)
        await api('notifications/' + soon.id, one, {}, 200, 'PATCH');
      assert.equal(
        (await api('notifications?summary=1', one)).unread,
        before - 1,
      );
      await edit({ priority: 'high' });
      await edit({ scheduled: time(-60) });
      await scan(clients.inspection);
      assert.equal(
        (await notices(one)).find((n) => n.kind === 'due_soon').id,
        soon.id,
      );
      assert.ok((await notices(one)).find((n) => n.id === soon.id).read_at);
      await edit({ due: time(120) });
      await scan(clients.inspection);
      assert.deepEqual(await deliveredKinds(one), ['rescheduled']);
      await api('notifications/' + soon.id, one, {}, 404, 'PATCH');
      const old = (await notices(one))[0];
      await Promise.all([
        edit({ assignee: second, due: time(-1) }),
        scan(clients.inspection),
      ]);
      await scan(clients.inspection);
      assert.deepEqual(await kinds(one), []);
      assert.deepEqual(await deliveredKinds(two), ['assigned', 'overdue']);
      await api('notifications/' + old.id, one, {}, 404, 'PATCH');
      await edit({ assignee: staff });
      assert.deepEqual(await kinds(two), []);
      await scan(clients.inspection);
      assert.deepEqual(await deliveredKinds(one), ['assigned', 'overdue']);
      // An edit holding the task lock makes the background scan skip this task.
      await edit({ due: time(15) });
      const concurrent = new Client({
        host: '127.0.0.1',
        port: 15473,
        user: 'inspection',
        database: 'inspection',
        password: env.INSPECTION_PASSWORD,
      });
      await concurrent.connect();
      try {
        await concurrent.query('set search_path to ' + schema);
        await concurrent.query('begin');
        await concurrent.query(
          'select id from inspection_tasks where id=$1 for update',
          [task.id],
        );
        await scan(clients.inspection);
        assert.deepEqual(await deliveredKinds(one), ['rescheduled']);
        await concurrent.query('commit');
        await Promise.all([scan(clients.inspection), scan(concurrent)]);
        assert.deepEqual(await deliveredKinds(one), ['due_soon', 'rescheduled']);
      } finally {
        await concurrent.end();
      }
    },
  );
  await t.test(
    'overview reconciles with visible task lists at Vietnam day boundaries',
    async () => {
      const api = (p, token, data, status) =>
        call(p, token, data, status, undefined, 'http://127.0.0.1:19386');
      const other = (await api('auth/me', two)).id;
      const now = new Date(),
        local = new Date(now.getTime() + 7 * 3600000);
      const midnight =
        Date.UTC(
          local.getUTCFullYear(),
          local.getUTCMonth(),
          local.getUTCDate(),
        ) -
        7 * 3600000;
      const day = 86400000;
      const fixtures = [
          [staff, 'carry', midnight - day, midnight, 'pending_review'],
          [staff, 'past', midnight - day, midnight - 1, 'assigned'],
          [staff, 'tomorrow', midnight + day, midnight + day * 2, 'assigned'],
          [other, 'closed', midnight - day, midnight - 1, 'completed'],
        ],
        fixtureIds = {};
      for (const [account, device, s, d, status] of fixtures) {
        const { rows } = await clients.inspection.query(
          "insert into inspection_tasks(store,creator,assignee,assignee_name,device,kind,priority,scheduled,due,status) values($1,$2,$3,$4,$5,'phone','normal',$6,$7,$8) returning id",
          [
            A,
            staff,
            account,
            account === staff ? 'Một' : 'Hai',
            device,
            new Date(s),
            new Date(d),
            status,
          ],
        );
        fixtureIds[device] = rows[0].id;
      }
      for (const token of [a, one, two, b]) {
        const summary = (await api('overview', token)).tasks,
          list = await api('tasks', token);
        assert.equal(summary.total, list.length);
        const predicates = {
          today: (r) =>
            Date.parse(r.due) >= midnight &&
            Date.parse(r.scheduled) < midnight + day,
          overdue: (r) =>
            Date.parse(r.due) < Date.now() &&
            !['completed', 'cancelled'].includes(r.status),
          pending: (r) => r.status === 'pending_review',
        };
        for (const [group, predicate] of Object.entries(predicates)) {
          const ids = list
            .filter(predicate)
            .map((r) => r.id)
            .sort();
          const filtered = await api('tasks?group=' + group, token);
          assert.deepEqual(filtered.map((r) => r.id).sort(), ids);
          assert.equal(summary[group], ids.length);
          if (token === a && group === 'today') {
            assert.ok(ids.includes(fixtureIds.carry));
            assert.ok(!ids.includes(fixtureIds.tomorrow));
          }
        }
        assert.deepEqual(
          summary.employees.map((e) => e.id).sort(),
          [...new Set(list.map((r) => r.assignee))].sort(),
        );
        for (const row of summary.employees) {
          const own = await api('tasks?assignee=' + row.id, token);
          assert.equal(own.length, row.total);
          assert.ok(own.every((t) => t.assignee === row.id));
        }
      }
      assert.deepEqual(
        await api('tasks?group=overdue&assignee=' + staff, two),
        [],
      );
      await api('tasks?group=unknown', one, null, 400);
      await api('overview', admin, null, 403);
      await api('overview', null, null, 401);
    },
  );
  function intakeImage(surface, sessionId) {
    const form = new FormData();
    form.append(
      'image',
      new Blob([Buffer.from([255, 216, 255, 0])]),
      'device.jpg',
    );
    form.append('intake', 'true');
    if (surface) form.append('surface', surface);
    if (sessionId) form.append('sessionId', sessionId);
    return form;
  }
  const receiptIds = [];
  await t.test(
    'staff confirms phone and keyboard receipts; only linked photos are shared',
    async () => {
      const session = randomUUID();
      const front = await intakeApi(
        'detections',
        one,
        intakeImage('front', session),
      );
      const back = await intakeApi(
        'detections',
        one,
        intakeImage('back', session),
      );
      const unrelated = await intakeApi(
        'detections',
        one,
        intakeImage('back', randomUUID()),
      );
      const keys = await intakeApi('keyboard-inspections', one, intakeImage());
      await intakeApi('receipts/photos/' + front.scanId, a, null, 404);
      await intakeApi('scans/' + front.scanId, two, null, 404);
      await intakeApi('keyboard-inspections', a, intakeImage(), 403);
      const draft = {
        id: randomUUID(),
        kind: 'phone',
        device: 'Máy nhận từ quầy',
        customerName: 'Khách thử',
        customerPhone: '+84 900 000 123',
        reportedIssue: 'Sạc chập chờn',
        conclusion: 'defect',
        note: 'Mặt lưng có vết nứt',
        imageIds: [front.scanId, back.scanId],
      };
      await intakeApi('receipts', a, draft, 403);
      await intakeApi('receipts', two, draft, 400);
      const invalidPhone = await intakeApi(
        'receipts',
        one,
        { ...draft, customerPhone: '0868' },
        400,
      );
      assert.equal(invalidPhone.message, 'Số điện thoại không hợp lệ');
      await intakeApi(
        'receipts',
        one,
        { ...draft, imageIds: [front.scanId, unrelated.scanId] },
        400,
      );
      const [saved, retried] = await Promise.all([
        intakeApi('receipts', one, draft),
        intakeApi('receipts', one, draft),
      ]);
      assert.equal(saved.id, retried.id);
      assert.equal(saved.author, 'one');
      assert.equal(saved.customer_phone, '+84900000123');
      await intakeApi('receipts', one, { ...draft, customerName: 'Khách khác' }, 409);
      await intakeApi('receipts', one, { ...draft, note: 'Khác' }, 409);
      await intakeApi('receipts', one, { ...draft, id: randomUUID() }, 400);
      const keyboardDraft = {
        ...draft,
        id: randomUUID(),
        kind: 'keyboard',
        device: 'Bàn phím nhận từ quầy',
        imageIds: [keys.inspectionId],
        conclusion: 'inconclusive',
        note: undefined,
      };
      const keyboardReceipt = await intakeApi('receipts', one, keyboardDraft);
      assert.equal(keyboardReceipt.note, '');
      assert.deepEqual(
        await intakeApi('receipts', one, { ...keyboardDraft, note: '   ' }),
        keyboardReceipt,
      );
      receiptIds.push(saved.id, keyboardReceipt.id);
      for (const token of [a, one, two]) {
        const detail = await intakeApi('receipts/' + saved.id, token);
        assert.equal(detail.customer_name, draft.customerName);
        assert.equal(detail.customer_phone, '+84900000123');
        assert.equal(detail.reported_issue, draft.reportedIssue);
        assert.equal(detail.note, draft.note);
        assert.deepEqual(
          detail.images.map((p) => p.surface),
          ['front', 'back'],
        );
        assert.equal(detail.images[0].result.status, 'estimated');
        await intakeApi('receipts/photos/' + front.scanId, token);
        await intakeApi(front.sourceImage.url.slice(5), token);
      }
      await intakeApi('receipts/' + saved.id, b, null, 404);
      await intakeApi('receipts/photos/' + front.scanId, b, null, 404);
      await intakeApi(front.sourceImage.url.slice(5), b, null, 404);
      const results = await intakeApi(
        'receipts?search=' + saved.id.slice(0, 8),
        a,
      );
      assert.deepEqual(
        results.items.map((r) => r.id),
        [saved.id],
      );
      assert.equal(results.items[0].customer_phone, undefined);
      assert.equal(results.stats.total, 2);
      assert.equal(results.stats.inconclusive, 1);
      assert.equal((await intakeApi('receipts', b)).stats.total, 0);
    },
  );
  await t.test(
    'private store message passes through Kafka and replay preserves the inbox and read status',
    async () => {
      const device = 'notifications/devices/' + randomUUID();
      const fid = 'f' + randomBytes(15).toString('base64url');
      await intakeApi(device, null, { fid }, 401);
      await intakeApi(device, one, { fid });
      const message = {
        id: randomUUID(),
        recipient: staff,
        title: 'Ca chiều',
        message: 'Kiểm tra kệ tiếp nhận.',
      };
      const before = (await intakeApi('notifications?summary=1', one)).unread;
      await intakeApi('notifications', two, message, 403);
      await intakeApi('notifications', b, message, 400);
      const notice = await intakeApi('notifications', a, message);
      assert.deepEqual(await intakeApi('notifications', a, message), notice);
      await intakeApi('notifications', a, { ...message, title: 'Khác' }, 409);
      await delivered();
      const outbox = await clients.inspection.query(
        'select id,published_at,consumed_at from notification_outbox where store_notice=$1',
        [notice.id],
      );
      assert.equal(outbox.rowCount, 1);
      const eventId = outbox.rows[0].id;
      assert.ok(outbox.rows[0].published_at && outbox.rows[0].consumed_at);
      await intakeApi(device, one, { fid });
      const job = await clients.inspection.query(
        'select registration from notification_push_jobs where event_id=$1',
        [eventId],
      );
      assert.equal(job.rowCount, 1);
      const { deliverNextPush } = require('../dist/notification-push');
      async function dispatch(send) {
        await clients.inspection.query('begin');
        try {
          const result = await deliverNextPush(clients.inspection, send);
          await clients.inspection.query('commit');
          return result;
        } catch (error) {
          await clients.inspection.query('rollback');
          throw error;
        }
      }
      let calls = 0;
      assert.equal(await dispatch(async (push) => {
        calls++;
        assert.equal(push.fid, fid);
        throw new Error('Synthetic transient FCM failure');
      }), true);
      assert.equal(calls, 1);
      assert.equal((await clients.inspection.query(
        'select attempts,finished_at from notification_push_jobs where event_id=$1',
        [eventId],
      )).rows[0].finished_at, null);
      assert.equal(await dispatch(async () => assert.fail('Retry ran before its backoff')), false);
      await clients.inspection.query(
        'update notification_push_jobs set next_attempt_at=now() where event_id=$1', [eventId],
      );
      const pushes = [];
      assert.equal(await dispatch(async (push) => {
        pushes.push(push);
        return 'fcm-test-message';
      }), true);
      assert.equal(pushes.length, 1);
      assert.equal(pushes[0].fid, fid);
      assert.equal(pushes[0].data.notice, notice.id);
      assert.equal(pushes[0].notification.body, message.message);
      assert.equal(pushes[0].notification.title, message.title);
      assert.ok((await clients.inspection.query(
        'select sent_at from notification_push_jobs where event_id=$1', [eventId],
      )).rows[0].sent_at);
      const inbox = await intakeApi('notifications', one);
      assert.equal(
        inbox.items.find((n) => n.id === notice.id).message,
        message.message,
      );
      assert.equal(
        (await intakeApi('notifications?summary=1', one)).unread,
        before + 1,
      );
      await intakeApi('notifications/' + notice.id, two, {}, 404, 'PATCH');
      await intakeApi('notifications/' + notice.id, one, {}, 200, 'PATCH');
      const producer = kafka.producer();
      await producer.connect();
      try {
        const [replay] = await producer.send({
          topic,
          messages: [{ key: eventId, value: JSON.stringify({ version: 1, eventId }) }],
        });
        await eventually(async () => {
          const [offsets] = await kafkaAdmin.fetchOffsets({ groupId, topics: [topic] });
          const offset = offsets.partitions.find((p) => p.partition === replay.partition)?.offset;
          return offset !== undefined && BigInt(offset) > BigInt(replay.baseOffset);
        }, 'Consumer did not acknowledge the replay');
      } finally {
        await producer.disconnect();
      }
      const entries = (await intakeApi('notifications', one)).items.filter((n) => n.id === notice.id);
      assert.equal(entries.length, 1);
      assert.ok(entries[0].read_at);
      assert.equal(await dispatch(async () => assert.fail('Replay enqueued another push')), false);
      assert.equal(
        (await intakeApi('notifications?summary=1', one)).unread,
        before,
      );
      await intakeApi(device, two, null, 200, 'DELETE');
      const otherSession = await login('one');
      await intakeApi(device, otherSession, { fid });
      const queued = await intakeApi('notifications', a, { ...message, id: randomUUID() });
      await delivered();
      await intakeApi('auth/logout', otherSession, {});
      assert.equal(await dispatch(async () => assert.fail('Logged-out session received push')), true);
      assert.equal((await clients.inspection.query(
        `select j.sent_at,j.finished_at from notification_push_jobs j
         join notification_outbox o on o.id=j.event_id where o.store_notice=$1`,
        [queued.id],
      )).rows[0].sent_at, null);
    },
  );
  await t.test('broadcast reaches each active employee once and preserves individual read status', async () => {
    const second = (await intakeApi('auth/me', two)).id;
    const activeStaff = (await intakeApi('stores/' + A + '/members', a))
      .filter((member) => member.active && member.role === 'staff')
      .map((member) => member.account).sort();
    assert.ok(activeStaff.includes(staff) && activeStaff.includes(second));
    const request = {
      id: randomUUID(), recipient: 'all', title: 'Lịch chung', message: 'Kiểm tra lịch bàn giao.',
    };
    await intakeApi('notifications', one, request, 403);
    const responses = await Promise.all([
      intakeApi('notifications', a, request),
      intakeApi('notifications', a, request),
    ]);
    assert.deepEqual(responses, [
      { recipientCount: activeStaff.length }, { recipientCount: activeStaff.length },
    ]);
    await intakeApi('notifications', a, { ...request, recipient: staff }, 409);
    await delivered();
    const records = (
      await clients.inspection.query(
        `select n.id,n.recipient,o.consumed_at from store_notifications n
         join notification_outbox o on o.store_notice=n.id where n.request_id=$1`,
        [request.id],
      )
    ).rows;
    assert.deepEqual(records.map((n) => n.recipient).sort(), activeStaff);
    assert.ok(records.every((n) => n.consumed_at));
    const history = await intakeApi('notifications/sent', a);
    const broadcasts = history.items.filter((item) => item.title === request.title);
    assert.equal(broadcasts.length, 1);
    assert.equal(broadcasts[0].message, request.message);
    assert.equal(broadcasts[0].recipient, null);
    assert.equal(broadcasts[0].recipient_count, activeStaff.length);
    assert.equal(broadcasts[0].delivered_count, activeStaff.length);
    assert.ok(history.items.some((item) =>
      item.recipient === staff && item.recipient_name && item.recipient_count === 1));
    assert.deepEqual((await intakeApi('notifications/sent', b)).items, []);
    await intakeApi('notifications/sent', one, null, 403);
    const older = await intakeApi('notifications/sent?before=' + broadcasts[0].id, a);
    assert.ok(older.items.length > 0);
    assert.ok(older.items.every((item) => BigInt(item.id) < BigInt(broadcasts[0].id)));
    const firstId = records.find((n) => n.recipient === staff).id;
    const secondId = records.find((n) => n.recipient === second).id;
    await intakeApi('notifications/' + firstId, one, {}, 200, 'PATCH');
    await intakeApi('notifications/' + secondId, one, {}, 404, 'PATCH');
    for (const [token, id] of [[a, firstId], [b, secondId]]) {
      assert.ok(!(await intakeApi('notifications', token)).items.some((n) => n.id === id));
    }
    assert.equal((await intakeApi('notifications', two)).items.find((n) => n.id === secondId).read_at, null);
    const member = 'stores/' + A + '/members/' + second;
    await intakeApi(member, a, { action: 'revoke' }, 200, 'PATCH');
    try {
      assert.deepEqual(await intakeApi('notifications', a, request), { recipientCount: activeStaff.length });
      const next = { ...request, id: randomUUID() };
      assert.deepEqual(await intakeApi('notifications', a, next), { recipientCount: activeStaff.length - 1 });
      await delivered();
      const newRecipients = await clients.inspection.query(
        'select recipient from store_notifications where request_id=$1', [next.id],
      );
      assert.deepEqual(
        newRecipients.rows.map((row) => row.recipient).sort(),
        activeStaff.filter((id) => id !== second),
      );
    } finally {
      await intakeApi(member, a, { action: 'restore' }, 200, 'PATCH');
    }
  });
  const inspectionsBeforeTransfer = (await call('overview', a)).recent.length;
  await t.test(
    'revoke, restore, transfer, retain history, reject stale roles',
    async () => {
      const path = 'stores/' + A + '/members/' + staff;
      await call(path, a, { action: 'revoke' }, 200, 'PATCH');
      await call('tasks/' + taskId, one, null, 403);
      await call('notifications', one, null, 403);
      await intakeApi('receipts/' + receiptIds[0], one, null, 403);
      await call('overview', one, null, 403);
      await call('tasks?week=2027-01-11', one, null, 403);
      const existing = await call('tasks/' + taskId, a);
      await call('tasks', a, existing, 400);
      for (const asset of assets) await call(asset, one, null, 403);
      await call('stores/' + B + '/members', b, { email: email('one') });
      await call(path, a, { action: 'restore' }, 409, 'PATCH');
      assert.deepEqual(await call('tasks', one), []);
      await call('tasks/' + taskId, one, null, 404);
      await call('tasks/' + taskId, b, existing, 404, 'PATCH');
      for (const asset of assets) await call(asset, one, null, 404);
      await call(
        'stores/' + B + '/members/' + staff,
        b,
        { action: 'revoke' },
        200,
        'PATCH',
      );
      await call(path, a, { action: 'restore' }, 200, 'PATCH');
      await call(path, a, { action: 'transfer' }, 200, 'PATCH');
      await call('notifications/sent', a, null, 403);
      assert.deepEqual((await call('notifications/sent', one)).items, []);
      await call(path, a, { action: 'revoke' }, 403, 'PATCH');
      await call(path, one, { action: 'revoke' }, 403, 'PATCH');
      assert.equal(
        (await call('stores/' + A + '/audit', one))[0].action,
        'transfer',
      );
      assert.equal(
        (await call('overview', one)).recent.length,
        inspectionsBeforeTransfer,
      );
    },
  );
  await t.test('controlled failure while a worker is offline', async () => {
    await new Promise((resolve) => workers[0].close(resolve));
    const form = new FormData();
    form.append('image', new Blob([Buffer.from([255, 216, 255, 0])]), 'x.jpg');
    await intakeApi('detections', one, form, 503);
    const session = randomUUID();
    const front = await intakeApi(
      'detections',
      two,
      intakeImage('front', session),
    );
    const back = await intakeApi(
      'detections',
      two,
      intakeImage('back', session),
    );
    assert.equal(front.status, 'processing_error');
    assert.equal(back.status, 'processing_error');
    const saved = await intakeApi('receipts', two, {
      id: randomUUID(),
      kind: 'phone',
      device: 'Máy ghi nhận thủ công',
      customerName: 'Khách thử',
      customerPhone: '0900000123',
      reportedIssue: 'Kiểm tra màn hình',
      conclusion: 'no_defect',
      note: 'Quan sát trực tiếp chưa thấy lỗi ngoại quan',
      imageIds: [front.scanId, back.scanId],
    });
    assert.equal(
      (await intakeApi('receipts/' + saved.id, one)).images.length,
      2,
    );
    await intakeApi('receipts/photos/' + front.scanId, one);
    assert.equal((await intakeApi('health')).phone, false);
    assert.ok((await intakeApi('overview', one)).recent.some(r => r.id === front.scanId));
  });
  await t.test(
    'legacy dry-run, worker UUID mapping, idempotent import and isolation',
    async () => {
      const { migrate } = require('../legacy.cjs');
      const { identity: source, store, inspection } = clients;
      const id = randomUUID(),
        worker = randomUUID();
      const url = '/api/damage-assets/' + worker + '/source.png';
      await source.query(
        'create table scans(id uuid,analysis_json text,created_at timestamptz default now()); create table keyboard_inspections(id uuid)',
      );
      await source.query('insert into scans(id,analysis_json) values($1,$2)', [
        id,
        JSON.stringify({
          scanId: id,
          sourceImage: { url },
          displayImage: { url },
          assets: { source: url },
          damage: { observed_surface: 'front' },
          severity: {},
        }),
      ]);
      const records = [{ kind: 'phone', store: A, id, account: staff }];
      const run = (apply) => migrate(source, store, inspection, records, apply);
      assert.equal((await run(false)).inserted, 1);
      await call('scans/' + worker, one, null, 404);
      assert.equal((await run(true)).inserted, 1);
      assert.equal((await run(true)).unchanged, 1);
      assert.equal((await call('scans/' + worker, one)).scanId, worker);
      await call('scans/' + worker, two, null, 404);
      await call('scans/' + worker, b, null, 404);
    },
  );
  await t.test(
    'password reset invalidates sessions, logout, expiry',
    async () => {
      // Earlier scenarios nearly exhaust the main gateway's API-wide limit.
      const mail = email('reset');
      await redis.del(env.OTP_REDIS_PREFIX + 'sends:email:' + mail);
      const { id } = await intakeApi('auth/forgot-password', null, { email: mail });
      const otp = { email: mail, code: codes[mail], id };
      const next = pass + 'new';
      await intakeApi('auth/reset-password', null, { ...otp, password: next }, 400);
      const wrongCode = otp.code === '000000' ? '111111' : '000000';
      await intakeApi('auth/verify-reset-otp', null, { ...otp, code: wrongCode }, 400);
      const { resetToken } = await intakeApi('auth/verify-reset-otp', null, otp);
      await intakeApi('auth/verify-reset-otp', null, otp, 400);
      await intakeApi('auth/me', users.reset, null, 200);
      const change = { email: mail, resetToken, password: next };
      await intakeApi('auth/reset-password', null, { ...change, password: 'short' }, 400);
      await intakeApi('auth/reset-password', null, change);
      await intakeApi('auth/reset-password', null, change, 400);
      await intakeApi('auth/me', users.reset, null, 401);
      const token = await login('reset', next, intakeApi);
      await intakeApi('auth/change-password', token, {
        current: next,
        password: pass,
      });
      await intakeApi('auth/me', token, null, 401);
      const last = await login('reset', pass, intakeApi);
      await intakeApi('auth/logout', last, {});
      await intakeApi('auth/me', last, null, 401);
      await clients.identity.query(
        'update ' + schema + ".sessions set expires=now()-interval '1 minute'",
      );
      await intakeApi('me/store', admin, null, 401);
    },
  );
});
