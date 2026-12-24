// Run from services with the normal local gateway running and the services build up to date.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { Pool } = require("pg");
process.loadEnvFile(".env");
const common = require("../dist/common");
const { Identity } = require("../dist/identity");
const { OtpStore } = require("../dist/otp-store");
const { Stores } = require("../dist/store");
const {
  deliverNextApplicationMail,
} = require("../dist/store-application-mail");

test("local OTP, application review, owner grant and email retry", async (t) => {
  const email = "approval-" + randomUUID() + "@example.test";
  const password = randomUUID();
  const storeName = "QA <Cửa hàng>";
  const messages = [];
  const fetchReal = global.fetch;
  async function api(path, token, body, status = body ? 201 : 200) {
    const response = await fetchReal("http://127.0.0.1:8080/api/" + path, {
      method: body ? "POST" : "GET",
      headers: {
        "content-type": "application/json",
        ...(token ? { authorization: "Bearer " + token } : {}),
      },
      body: body && JSON.stringify(body),
    });
    assert.equal(response.status, status, path);
    return response.json();
  }
  const pool = (name) =>
    new Pool({
      host: "127.0.0.1",
      database: name,
      user: name,
      port: name === "store" ? 15472 : 15471,
      password: process.env[name.toUpperCase() + "_PASSWORD"],
    });
  const identityDb = pool("identity"),
    storeDb = pool("store");
  const otp = new OtpStore();
  const identity = new Identity(otp);
  let admin, client;
  t.after(async () => {
    if (client) {
      await client.query("rollback");
      client.release();
    }
    otp.onApplicationShutdown();
    await storeDb.query(
      "delete from public.store_applications where email=$1",
      [email],
    );
    await identityDb.query(
      "delete from sessions where account in (select id from accounts where email=$1)",
      [email],
    );
    await identityDb.query("delete from accounts where email=$1", [email]);
    if (admin) await api("auth/logout", admin, {});
    await Promise.all([identityDb.end(), storeDb.end()]);
  });
  otp.onModuleInit();
  for (let attempt = 0; ; attempt++) {
    try {
      await otp.ready();
      break;
    } catch (error) {
      if (attempt === 30) throw error;
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }
  common.db = identityDb;
  let failFirstDecision = true;
  t.mock.method(global, "fetch", async (url, opts) => {
    if (!String(url).startsWith("https://api.brevo.com/"))
      return fetchReal(url, opts);
    if (String(url).endsWith("/senders"))
      return Response.json({
        senders: [{ active: true, email: "sender@example.test" }],
      });
    const mail = JSON.parse(opts.body);
    assert.equal(mail.to[0].email, email);
    if (mail.subject.includes("từ chối") && failFirstDecision) {
      failFirstDecision = false;
      return new Response("", { status: 503 });
    }
    messages.push(mail);
    return Response.json({ messageId: randomUUID() });
  });
  const { id } = await identity.register(
    { headers: { "x-client-ip": email } },
    { email, name: "Khách QA", password },
  );
  const code = messages[0].textContent.match(/\b\d{6}\b/)[0];
  assert(messages[0].htmlContent.includes(code));
  await api("auth/verify-otp", null, { id, email, code });
  // Exercise a signed-in guest whose existing account has no store OTP verification.
  await identityDb.query("update accounts set store_otp_verified=false where email=$1", [email]);
  const { token, user } = await api("auth/login", null, { email, password });
  assert.equal(user.otpVerified, false);
  admin = (
    await api("auth/login", null, {
      email: process.env.ADMIN_EMAIL,
      password:
        process.env.LOCAL_TEST_ADMIN_PASSWORD ||
        require("../.local/demo.json").password,
    })
  ).token;
  const appPath = "me/store-applications",
    queue = "platform/store-applications";
  await api(appPath, null, { name: storeName }, 401);
  const application = await api(appPath, token, {
    name: storeName,
    contact: "QA",
  });
  await api(appPath, token, { name: storeName }, 409);
  await api(queue, token, undefined, 403);
  assert((await api(queue, admin)).some((item) => item.id === application.id));
  assert.equal((await api("me/store", token)).application.status, "pending");
  await api(
    queue + "/" + application.id + "/review",
    token,
    { status: "approved" },
    403,
  );

  // Keep decisions and deliveries in this transaction so the live mail worker
  // can never claim a test message. Use the same SQL and controller as the gateway.
  client = await storeDb.connect();
  await client.query("begin");
  await client.query(
    "create temporary table store_applications (like public.store_applications including all) on commit drop",
  );
  await client.query(
    "insert into store_applications select * from public.store_applications where id=$1",
    [application.id],
  );
  common.db = client;
  t.mock.method(common, "transaction", async (work) => work(client));
  const internalReal = common.internal;
  t.mock.method(common, "internal", (service, path, req, body, ...rest) =>
    path === "/internal/store-decision-mail"
      ? identity.decision(body)
      : internalReal(service, path, req, body, ...rest),
  );
  const shops = new Stores();
  const asAdmin = { headers: { authorization: "Bearer " + admin } },
    asGuest = { headers: { authorization: "Bearer " + token } };
  await shops.review(asAdmin, application.id, {
    status: "rejected",
    reason: "Thiếu <liên hệ>",
  });
  const rejected = await shops.context(asGuest);
  assert.equal(rejected.store, null);
  assert.equal(rejected.application.reason, "Thiếu <liên hệ>");
  await deliverNextApplicationMail();
  const retry = (
    await client.query(
      "select mail_sent,mail_due>now() as delayed from store_applications",
    )
  ).rows[0];
  assert.equal(retry.mail_sent, null);
  assert.equal(retry.delayed, true);
  await client.query(
    "update store_applications set mail_due=now() where id=$1",
    [application.id],
  );
  await deliverNextApplicationMail();
  const next = await shops.apply(asGuest, { name: storeName });
  await shops.review(asAdmin, next.id, { status: "approved" });
  await assert.rejects(
    shops.review(asAdmin, next.id, { status: "approved" }),
    (e) => e.getStatus() === 409,
  );
  const approved = await shops.context(asGuest);
  assert.equal(approved.store.role, "owner");
  assert.equal(approved.store.name, storeName);
  await deliverNextApplicationMail();
  assert.equal(await deliverNextApplicationMail(), false);
  assert.equal(messages.length, 3);
  assert(messages[1].subject.includes(`[${application.id.slice(0, 8).toUpperCase()}]`));
  assert(messages[2].subject.includes(storeName));
  assert(messages[2].subject.includes(`[${next.id.slice(0, 8).toUpperCase()}]`));
  assert(messages[1].htmlContent.includes("&lt;liên hệ&gt;"));
  assert(messages[2].htmlContent.includes("&lt;Cửa hàng&gt;"));
  assert(
    messages.every(
      (mail) => mail.textContent && mail.htmlContent.includes("style="),
    ),
  );
});
