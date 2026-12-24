// Run from services against the normal local gateway. Only this run's fixtures are removed.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { Pool } = require("pg");
const { encode } = require("../dist/identity");
process.loadEnvFile(".env");

function database(name, port) {
  return new Pool({
    host: "127.0.0.1",
    port,
    database: name,
    user: name,
    password: process.env[name.toUpperCase() + "_PASSWORD"],
  });
}
async function api(
  path,
  token,
  body,
  status = body ? 201 : 200,
  method = body ? "POST" : "GET",
) {
  const res = await fetch("http://127.0.0.1:8080/api/" + path, {
    method,
    headers: {
      "content-type": "application/json",
      ...(token ? { authorization: "Bearer " + token } : {}),
    },
    body: body && JSON.stringify(body),
  });
  const result = await res.json();
  assert.equal(res.status, status, path + " " + JSON.stringify(result.message));
  return result;
}
test("receipt work on Gateway 8080", async (t) => {
  const identity = database("identity", 15471),
    stores = database("store", 15472),
    inspection = database("inspection", 15473);
  const shop = randomUUID(),
    photo = randomUUID(),
    receipt = randomUUID();
  const front = randomUUID(),
    back = randomUUID(),
    phoneReceipt = randomUUID();
  const staff = randomUUID(),
    second = randomUUID(),
    owner = randomUUID();
  const users = [staff, second, owner];
  const password = randomUUID(),
    digest = await encode(password),
    tokens = [];
  t.after(async () => {
    try {
      await inspection.query(
        "delete from notification_outbox where store_notice in (select id from store_notifications where store=$1)",
        [shop],
      );
      await inspection.query("delete from store_notifications where store=$1", [
        shop,
      ]);
      await inspection.query(
        "delete from store_notification_requests where store=$1",
        [shop],
      );
      await inspection.query(
        "delete from receipt_work_events where receipt=any($1::uuid[])",
        [[receipt, phoneReceipt]],
      );
      await inspection.query(
        "delete from intake_photos where inspection_id=any($1::uuid[])",
        [[photo, front, back]],
      );
      await inspection.query(
        "delete from intake_receipts where id=any($1::uuid[])",
        [[receipt, phoneReceipt]],
      );
      await inspection.query(
        "delete from inspections where id=any($1::uuid[])",
        [[photo, front, back]],
      );
      await stores.query("delete from members where store=$1", [shop]);
      await stores.query("delete from stores where id=$1", [shop]);
      await identity.query(
        "delete from sessions where account=any($1::uuid[])",
        [users],
      );
      await identity.query("delete from accounts where id=any($1::uuid[])", [
        users,
      ]);
    } finally {
      await Promise.all([inspection.end(), stores.end(), identity.end()]);
    }
  });
  await stores.query(
    "insert into stores(id,name) values($1,'Receipt workflow test')",
    [shop],
  );
  for (const id of users) {
    const email = id + "@example.test",
      role = id === owner ? "owner" : "staff";
    await identity.query(
      "insert into accounts(id,email,name,password) values($1,$2,$3,$4)",
      [id, email, role, digest],
    );
    await stores.query(
      "insert into members(store,account,email,name,role) values($1,$2,$3,$4,$4)",
      [shop, id, email, role],
    );
    tokens.push((await api("auth/login", null, { email, password })).token);
  }
  const [firstToken, secondToken, ownerToken] = tokens;
  await inspection.query(
    `insert into inspections(id,store,account,author,kind,batch,result)
    values($1,$2,$3,'staff','keyboard',$1,jsonb_build_object('inspectionId',$1::uuid,'status','completed'))`,
    [photo, shop, staff],
  );
  await inspection.query(
    "insert into intake_photos(inspection_id,mime,original) values($1,'image/png',$2)",
    [photo, Buffer.from("fixture")],
  );
  const keyboard = (token) => api("keyboard-inspections", token);
  assert.equal((await keyboard(ownerToken)).totalElements, 0);
  const saved = await api("receipts", firstToken, {
    id: receipt,
    device: "Bàn phím",
    customerName: "Khách",
    customerPhone: "0900000000",
    kind: "keyboard",
    reportedIssue: "Kiểm tra",
    conclusion: "inconclusive",
    imageIds: [photo],
  });
  assert.equal(saved.assignee, staff);
  assert.equal(saved.work_status, "in_progress");
  for (const token of [firstToken, ownerToken]) {
    const page = await keyboard(token);
    assert.equal(page.totalElements, 1);
    assert.equal(page.content[0].inspectionId, photo);
    assert.equal(page.content[0].deviceInfo, saved.device);
    assert.equal(
      (await api("keyboard-inspections/" + photo, token)).deviceInfo,
      saved.device,
    );
  }
  assert.equal((await keyboard(secondToken)).totalElements, 0);
  const initialWork = (await api("receipts", firstToken)).work;
  assert.equal(initialWork.in_progress, 1);
  const detail = "receipts/" + receipt;
  const act = (token, action, version, extra = {}, status) =>
    api(detail + "/work", token, { action, version, ...extra }, status);
  const list = async (token, scope) =>
    (await api("receipts?scope=" + scope, token)).items.map((r) => r.id);
  assert.deepEqual(await list(firstToken, "mine"), [receipt]);
  await act(secondToken, "complete", 0, {}, 403);
  await act(ownerToken, "complete", 0, {}, 403);
  await act(firstToken, "return", 0, { reason: "  " }, 400);
  await act(firstToken, "return", 0, { reason: "Cần người chuyên bàn phím" });
  // Wait for the real Kafka consumer to publish the committed notification.
  let returned;
  for (let i = 0; i < 120 && !returned; i++) {
    const inbox = await api("notifications", ownerToken);
    returned = inbox.items.find((n) => n.receipt === receipt);
    if (!returned) await new Promise((resolve) => setTimeout(resolve, 500));
  }
  assert.ok(returned);
  assert.match(returned.message, /Cần người chuyên bàn phím/);
  assert.equal(returned.read_at, null);
  const { deliverNextPush } = require("../dist/notification-push");
  const client = await inspection.connect();
  try {
    // Isolate the sender in this transaction so no push is sent to a real user.
    await client.query("begin");
    await client.query(
      "create temporary table notification_push_jobs (like public.notification_push_jobs including all) on commit drop",
    );
    const registration = randomUUID();
    const digest = require("node:crypto")
      .createHash("sha256")
      .update(ownerToken)
      .digest("hex");
    await client.query(
      `insert into notification_push_devices
      (installation,registration,account,store,role,session_digest,fid)
      values($1,$1,$2,$3,'owner',$4,$5)`,
      [registration, owner, shop, digest, randomUUID()],
    );
    await client.query(
      `insert into notification_push_jobs(event_id,registration,expires_at)
      select id,$1,now()+interval '1 hour' from notification_outbox where store_notice=$2`,
      [registration, returned.id],
    );
    let push;
    await deliverNextPush(client, async (message) => {
      push = message;
      return "test";
    });
    assert.equal(push.notification.body, returned.message);
    assert.equal(push.notification.title, returned.title);
    assert.equal(push.data.receipt, receipt);
    assert.equal(push.data.notice, returned.id);
  } finally {
    await client.query("rollback");
    client.release();
  }
  const readPath = "notifications/" + returned.id;
  await api(readPath, secondToken, {}, 404, "PATCH");
  const read = await api(readPath, ownerToken, {}, 200, "PATCH");
  assert.equal(read.receipt, receipt);
  const fromNotice = await api("receipts/" + read.receipt, ownerToken);
  assert.equal(fromNotice.assignmentStore, shop);
  assert.equal(fromNotice.history[0].reason, "Cần người chuyên bàn phím");
  assert.deepEqual(await list(firstToken, "mine"), []);
  assert.deepEqual(await list(ownerToken, "unassigned"), [receipt]);
  await act(firstToken, "assign", 1, { assignee: second }, 403);
  await act(ownerToken, "assign", 1, { assignee: owner }, 400);
  const assigned = await Promise.allSettled(
    [1, 2].map(() => act(ownerToken, "assign", 1, { assignee: second })),
  );
  assert.equal(assigned.filter((r) => r.status === "fulfilled").length, 1);
  const inbox = await api("notifications", secondToken);
  const notices = inbox.items.filter((item) => item.receipt === receipt);
  assert.equal(notices.length, 1);
  const [notice] = notices;
  assert.equal(notice.title, "Phiếu tiếp nhận được giao");
  assert.ok(notice.message.includes(receipt.slice(0, 8).toUpperCase()));
  assert.ok(notice.message.includes(saved.device));
  assert.equal(notice.read_at, null);
  assert.equal((await api("notifications?summary=1", secondToken)).unread, 1);
  const sent = (await api("notifications/sent", ownerToken)).items.find(
    (item) => item.id === notice.id,
  );
  assert.equal(sent.recipient, second);
  assert.equal(sent.delivered_count, 1);
  await api("notifications/" + notice.id, firstToken, {}, 404, "PATCH");
  const opened = await api(
    "notifications/" + notice.id,
    secondToken,
    {},
    200,
    "PATCH",
  );
  assert.equal(opened.receipt, receipt);
  assert.equal(
    (await api("receipts/" + opened.receipt, secondToken)).canWork,
    true,
  );
  assert.equal((await api("notifications?summary=1", secondToken)).unread, 0);
  await act(firstToken, "complete", 2, {}, 403);
  assert.deepEqual(await list(secondToken, "mine"), [receipt]);
  await act(secondToken, "complete", 0, {}, 409);
  await act(secondToken, "complete", 2);
  await act(secondToken, "return", 3, { reason: "Stale" }, 409);
  assert.deepEqual(await list(ownerToken, "unassigned"), []);
  assert.deepEqual(await list(secondToken, "mine"), []);
  const done = await api(detail, ownerToken);
  assert.equal(done.work_status, "completed");
  assert.equal(done.work_version, 3);
  assert.deepEqual(
    done.history.map((item) => item.action),
    ["complete", "assign", "return"],
  );
  const after = (await api("receipts", ownerToken)).work;
  assert.deepEqual(
    [after.in_progress, after.completed, after.unassigned],
    [0, 1, 0],
  );
  assert.equal(
    (await api("receipts?scope=completed", firstToken)).items.length,
    0,
  );
  assert.equal(
    (await api("receipts?scope=completed", secondToken)).items[0].id,
    receipt,
  );
  assert.equal(done.history[2].reason, "Cần người chuyên bàn phím");
  assert.equal(
    (
      await inspection.query(
        "select recipient from store_notifications where store=$1 and recipient_role='staff'",
        [shop],
      )
    ).rows[0].recipient,
    second,
  );
  // A saved phone session spanning midnight in Vietnam belongs to one day.
  for (const [id, surface, created] of [
    [front, "front", "2026-12-20T16:59:59Z"],
    [back, "back", "2026-12-20T17:00:00Z"],
  ]) {
    await inspection.query(
      `insert into inspections(id,store,account,author,kind,batch,surface,result,created)
      values($1,$2,$3,'staff','phone',$4,$5,jsonb_build_object('scanId',$1::uuid),$6)`,
      [id, shop, staff, front, surface, created],
    );
    await inspection.query(
      "insert into intake_photos(inspection_id,mime,original) values($1,'image/png',$2)",
      [id, Buffer.from("fixture")],
    );
  }
  assert.deepEqual(await api("scans/dates", ownerToken), []);
  await api("receipts", firstToken, {
    id: phoneReceipt,
    kind: "phone",
    device: "Điện thoại đã nhận",
    customerName: "Khách",
    customerPhone: "0900000000",
    reportedIssue: "Kiểm tra",
    conclusion: "inconclusive",
    imageIds: [front, back],
  });
  for (const token of [firstToken, ownerToken]) {
    const days = await api("scans/dates", token);
    assert.deepEqual(days, [
      { date: "2026-12-21", sessionCount: 1, scanCount: 2, hasDefectCount: 0 },
    ]);
    const [session] = await api("scans/sessions?date=" + days[0].date, token);
    assert.equal(session.frontScan.scanId, front);
    assert.equal(session.backScan.scanId, back);
    assert.equal(session.deviceInfo, "Điện thoại đã nhận");
    assert.equal(
      (await api("scans/" + front, token)).deviceInfo,
      session.deviceInfo,
    );
  }
  assert.deepEqual(await api("scans/dates", secondToken), []);

  const phoneWork = "receipts/" + phoneReceipt + "/work";
  await api(phoneWork, secondToken, { action: "claim", version: 0 }, 409);
  await api(phoneWork, firstToken, {
    action: "return",
    version: 0,
    reason: "Bận tiếp nhận",
  });
  assert.deepEqual(await list(secondToken, "unassigned"), [phoneReceipt]);
  assert.equal(
    (await api("receipts/" + phoneReceipt, secondToken)).canClaim,
    true,
  );
  assert.equal(
    (await api("receipts/" + phoneReceipt, ownerToken)).canClaim,
    false,
  );
  await api(phoneWork, ownerToken, { action: "claim", version: 1 }, 403);

  // Both employees submit the same version before seeing the new assignment.
  const candidates = [firstToken, secondToken];
  const results = await Promise.all(
    candidates.map((token) =>
      fetch("http://127.0.0.1:8080/api/" + phoneWork, {
        method: "POST",
        headers: {
          authorization: "Bearer " + token,
          "content-type": "application/json",
        },
        body: JSON.stringify({ action: "claim", version: 1, assignee: owner }),
      }),
    ),
  );
  assert.deepEqual(results.map((r) => r.status).sort(), [201, 409]);
  await Promise.all(results.map((r) => r.text()));
  const winner = results.findIndex((r) => r.status === 201);
  const winnerToken = candidates[winner],
    loserToken = candidates[1 - winner];
  const claimed = await api("receipts/" + phoneReceipt, winnerToken);
  assert.equal(claimed.assignee, [staff, second][winner]);
  assert.equal(claimed.history[0].action, "claim");
  assert.equal(claimed.canWork, true);
  assert.equal(claimed.canClaim, false);
  assert.deepEqual(await list(winnerToken, "mine"), [phoneReceipt]);
  assert.deepEqual(await list(loserToken, "mine"), []);
  assert.deepEqual(await list(ownerToken, "unassigned"), []);
  await api(
    phoneWork,
    ownerToken,
    { action: "assign", version: 2, assignee: second },
    409,
  );
  await api(phoneWork, winnerToken, { action: "complete", version: 2 });
  await api(phoneWork, loserToken, { action: "claim", version: 3 }, 409);
});
