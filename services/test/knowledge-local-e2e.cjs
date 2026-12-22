/* Opt-in, run after npm run build: node test/knowledge-local-e2e.cjs
 * Uses a uniquely named, disposable localhost Postgres container, synthetic identities,
 * real Gateway and Store. Only --live sends synthetic requests to Gemini. */
"use strict";
const { fork, execFileSync } = require("node:child_process");
const { randomUUID, randomBytes } = require("node:crypto");
const { createServer } = require("node:http");
const { once } = require("node:events");
const { setTimeout: wait } = require("node:timers/promises");
const assert = require("node:assert/strict");
const { Client } = require("pg");
const { docx, xlsx } = require("./knowledge-fixtures.cjs");
const browserRun = process.argv.includes("--web");
const live = process.argv.includes("--live");
function liveKey() {
  const fs = require("node:fs");
  const file = fs.existsSync(".env")
    ? require("node:util").parseEnv(fs.readFileSync(".env", "utf8"))
    : {};
  const key =
    process.env.KNOWLEDGE_GEMINI_API_KEY ||
    file.KNOWLEDGE_GEMINI_API_KEY ||
    process.env.GEMINI_API_KEY ||
    file.GEMINI_API_KEY;
  if (!key) throw new Error("Missing API key for --live");
  return key;
}
const docker = (...args) =>
  execFileSync("docker", args, {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
  }).trim();
const suffix = randomBytes(5).toString("hex"),
  name = "qldapm-rag-test-" + suffix;
const password = randomBytes(20).toString("hex"),
  internal = randomBytes(24).toString("hex");
let spawned = false,
  postgres,
  identity;
const processes = [];
const actors = Object.fromEntries(
  ["owner", "staff", "other", "revoked", "staff2", "staff3"].map((v) => [
    v,
    { id: randomUUID(), email: v + "@example.invalid", name: v, admin: false },
  ]),
);
const store = randomUUID(),
  foreign = randomUUID();
const listen = async (s) => {
  s.listen(0, "127.0.0.1");
  await once(s, "listening");
  return s.address().port;
};
const close = (s) => new Promise((r) => s.close(r));
const vacant = async () => {
  const s = createServer();
  const p = await listen(s);
  await close(s);
  return p;
};
async function eventually(f, label) {
  for (let i = 0; i < 45; i++) {
    try {
      const r = await f();
      if (r) return r;
    } catch (_) {}
    await wait(250);
  }
  throw new Error("Timeout: " + label);
}
const date = (day = 0) =>
  new Date(Date.now() + (7 + day * 24) * 3600_000).toISOString().slice(0, 10);
const form = (buf, name, fields = {}) => {
  const f = new FormData();
  f.set("file", new Blob([buf]), name);
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
};
async function main() {
  docker(
    "run",
    "--pull",
    "never",
    "--rm",
    "-d",
    "--name",
    name,
    "-p",
    "127.0.0.1::5432",
    "-e",
    "POSTGRES_USER=store",
    "-e",
    "POSTGRES_DB=store",
    "-e",
    "POSTGRES_PASSWORD=" + password,
    process.env.KNOWLEDGE_TEST_POSTGRES_IMAGE || "postgres:17",
  );
  spawned = true;
  const dbPort = docker("port", name, "5432/tcp").match(
    /127\.0\.0\.1:(\d+)/,
  )[1];
  const dbConfig = {
    host: "127.0.0.1",
    port: Number(dbPort),
    user: "store",
    database: "store",
    password,
    connectionTimeoutMillis: 500,
  };
  await eventually(async () => {
    const d = new Client(dbConfig);
    try {
      await d.connect();
      return (await d.query("select 1")).rowCount;
    } finally {
      await d.end().catch(() => {});
    }
  }, "postgres");
  postgres = new Client(dbConfig);
  await postgres.connect();
  identity = createServer(async (req, res) => {
    if (
      browserRun &&
      req.headers["x-internal"] === internal &&
      req.url === "/auth/login" &&
      req.method === "POST"
    ) {
      const bits = [];
      for await (const b of req) bits.push(b);
      const submitted = JSON.parse(Buffer.concat(bits).toString("utf8"));
      const person = Object.entries(actors).find(
        ([, v]) => v.email === submitted.email,
      );
      if (person && submitted.password === "synthetic-rag-test") {
        res.writeHead(201, { "content-type": "application/json" });
        return res.end(JSON.stringify({ token: person[0] }));
      }
    }
    if (
      browserRun &&
      req.headers["x-internal"] === internal &&
      ["/notifications?summary=1", "/overview", "/receipts"].includes(req.url)
    ) {
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(
        JSON.stringify(
          req.url === "/receipts"
            ? { stats: { today: 0, total: 0, inconclusive: 0 }, items: [] }
            : req.url === "/overview"
              ? { tasks: null }
              : { unread: 0 },
        ),
      );
    }
    const u = actors[(req.headers.authorization || "").replace("Bearer ", "")];
    if (
      browserRun &&
      u &&
      req.headers["x-internal"] === internal &&
      req.url === "/internal/profiles" &&
      req.method === "POST"
    ) {
      const bits = [];
      for await (const b of req) bits.push(b);
      const { ids } = JSON.parse(Buffer.concat(bits).toString("utf8"));
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(
        JSON.stringify(
          Object.values(actors).filter(
            (a) => Array.isArray(ids) && ids.includes(a.id),
          ),
        ),
      );
    }
    if (
      req.headers["x-internal"] !== internal ||
      req.url !== "/auth/me" ||
      !u
    ) {
      res.writeHead(401, { "content-type": "application/json" });
      return res.end("{}");
    }
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify(u));
  });
  const identityPort = await listen(identity),
    storePort = await vacant(),
    gatePort = await vacant();
  const start = (service, port) => {
    const p = fork("./dist/main.js", [service], {
      execArgv: live
        ? []
        : ["--require", require.resolve("./knowledge-provider-stub.cjs")],
      env: {
        ...process.env,
        HOST: "127.0.0.1",
        PORT: String(port),
        DB_HOST: "127.0.0.1",
        DB_PORT: dbPort,
        STORE_PASSWORD: password,
        INTERNAL_KEY: internal,
        IDENTITY_URL: "http://127.0.0.1:" + identityPort,
        STORE_URL: "http://127.0.0.1:" + storePort,
        INSPECTION_URL: "http://127.0.0.1:" + identityPort,
        WEB_DIR: "../app/build/rag-qa-web",
        KNOWLEDGE_TEST_FIXTURE: live ? "0" : "1",
        KNOWLEDGE_PROVIDER: "gemini",
        KNOWLEDGE_GEMINI_API_KEY:
          live && service === "store" ? liveKey() : "mock",
        KNOWLEDGE_ENABLE_PGVECTOR:
          process.env.KNOWLEDGE_TEST_PGVECTOR === "1" ? "1" : "0",
        KNOWLEDGE_CATALOG_JSON: "",
      },
      stdio: "inherit",
    });
    processes.push(p);
    return p;
  };
  let storeProc = start("store", storePort);
  await eventually(async () => {
    const r = await fetch("http://127.0.0.1:" + storePort + "/ready", {
      headers: { "x-internal": internal },
    });
    return r.ok;
  }, "store migration");
  await postgres.query("insert into stores(id,name) values($1,$2),($3,$4)", [
    store,
    "MVP Test Store",
    foreign,
    "Second Store",
  ]);
  for (const [k, a] of Object.entries(actors)) {
    await postgres.query(
      "insert into members(store,account,email,name,role,active) values($1,$2,$3,$4,$5,$6)",
      [
        k === "other" ? foreign : store,
        a.id,
        a.email,
        a.name,
        k === "owner" || k === "other" ? "owner" : "staff",
        k !== "revoked",
      ],
    );
  }
  start("gateway", gatePort);
  // Our Gateway is ready once it responds; /api/health expects two other product services.
  await eventually(async () => {
    const r = await fetch(
      "http://127.0.0.1:" +
        gatePort +
        "/api/stores/" +
        store +
        "/knowledge/catalog",
    );
    return r.status === 401;
  }, "gateway");
  const base =
    "http://127.0.0.1:" + gatePort + "/api/stores/" + store + "/knowledge";
  let n = 0;
  const call = async (who, path, data, status) => {
    const multipart = data instanceof FormData,
      headers = { authorization: "Bearer " + who };
    if (data != null && !multipart)
      headers["content-type"] = "application/json";
    const r = await fetch(base + path, {
      method: data == null ? "GET" : "POST",
      headers,
      body: data == null ? undefined : multipart ? data : JSON.stringify(data),
    });
    const txt = await r.text();
    let body;
    try {
      body = JSON.parse(txt);
    } catch {
      body = txt;
    }
    if (status == 2) assert.ok(r.ok, path + ": " + r.status + " " + txt);
    else assert.equal(r.status, status, path + " " + txt);
    n++;
    return body;
  };
  const upload = async (f = 550000, day = 0, opts = {}) =>
    call(
      "owner",
      "/price-imports",
      form(
        await xlsx(
          opts.rows || [
            ["IPHONE_13", "THAY_PIN", "LOAI_A", f - 100000, 100000],
          ],
        ),
        "prices.xlsx",
        { effectiveFrom: date(day) },
      ),
      2,
    );
  const ask = async (who, q, kind = "both", extra = {}) =>
    call(who, "/ask", { question: q, mode: kind, ...extra }, 2);
  const q = "Thay pin iPhone 13 loại A và bảo hành thế nào?";
  if (live) {
    await require("./knowledge-live.cjs")({ call, ask, form, date });
    if (browserRun)
      await require("./knowledge-web-smoke.cjs")(
        "http://127.0.0.1:" + gatePort,
        actors,
      );
    console.log("PASS Gemini live", n, "HTTP checks");
    return;
  }
  const first = await upload();
  assert.equal(first.rows[0].change, "added");
  assert.equal((await ask("staff", q, "price")).price.status, "not_found");
  assert.equal(
    (await call("owner", "/price-imports/" + first.id + "/apply", {}, 2))
      .changed,
    1,
  );
  assert.equal(
    (await call("owner", "/price-imports/" + first.id + "/apply", {}, 2))
      .changed,
    1,
  );
  const goodPrice = (await ask("staff", q, "price")).price.quote;
  assert.equal(goodPrice.totalVnd, 550000);
  assert.equal(goodPrice.partVnd, 450000);
  assert.equal(goodPrice.laborVnd, 100000);
  const futurePreview = await upload(600000, 1);
  const stale = await upload(700000, 1);
  await call("owner", "/price-imports/" + futurePreview.id + "/apply", {}, 2);
  await call("owner", "/price-imports/" + stale.id + "/apply", {}, 409);
  const futureEqual = await upload(600000);
  assert.equal(futureEqual.rows[0].change, "conflict");
  assert.equal(
    (await ask("staff", q, "price", { asOf: date(1) })).price.quote.totalVnd,
    600000,
  );
  assert.equal((await ask("staff", q, "price")).price.quote.totalVnd, 550000);
  const bad = await upload(0, 1, {
    rows: [
      ["IPHONE_13", "THAY_PIN", "LOAI_B", { formula: "2+2", value: 4 }, 100000],
    ],
  });
  assert.equal(bad.errors.length, 1);
  await call("owner", "/price-imports/" + bad.id + "/apply", {}, 400);
  const ambiguous = await ask(
    "staff",
    "Thay pin iPhone 13 hoặc iPhone 13 Pro loại A",
    "price",
  );
  assert.equal(ambiguous.price.status, "clarify");
  assert.equal(ambiguous.price.options.length, 1);
  assert.deepEqual(ambiguous.price.missing, ["device"]);
  const empty = await ask("staff2", "Thay loa loại A", "price");
  assert.equal(empty.price.status, "not_found");
  const { prices } = require("./knowledge-demo.cjs");
  const more = await upload(0, 0, { rows: prices.slice(2) });
  await call("owner", "/price-imports/" + more.id + "/apply", {}, 2);
  for (const suffix of ["Pro Max", "mini", "Plus", "ProMax"]) {
    const unknown = await ask(
      "staff2",
      "Thay pin iPhone 13 " + suffix + " loại A",
      "price",
    );
    assert.equal(unknown.price.reason, "unknown_variant");
    assert.equal(unknown.price.quote, undefined);
  }
  const page = await ask("staff2", "Giá sửa máy?", "price");
  assert.equal(page.price.options.length, 20);
  assert.equal(page.price.moreOptions, true);
  const tail = await ask("staff2", "Giá sửa máy?", "price", {
    optionOffset: 20,
  });
  assert.equal(tail.price.moreOptions, false);
  assert.equal(
    new Set(
      [...page.price.options, ...tail.price.options].map((v) =>
        JSON.stringify(v),
      ),
    ).size,
    23,
  );
  const chosen = await ask("staff2", "Giá sửa máy?", "price", {
    selection: tail.price.options[0],
  });
  assert.equal(chosen.price.status, "answer");
  const mixed = await upload(0, 1, {
    rows: [prices[2], [...prices[3].slice(0, 3), 1210000, 120000]],
  });
  assert.equal(
    (await call("owner", "/price-imports/" + mixed.id + "/apply", {}, 2))
      .changed,
    1,
  );
  const history = await call("owner", "/price-imports", null, 2);
  const detail = await call("owner", "/price-imports/" + mixed.id, null, 2);
  for (const item of [history.find((v) => v.id === mixed.id), detail]) {
    assert.equal(item.changed_count, 1);
    assert.equal(item.row_count, 2);
    assert.equal(item.applied_by_name, actors.owner.name);
    assert.equal(item.applied_by_email, actors.owner.email);
    assert.ok(item.applied_at);
  }
  await call("staff", "/price-imports/" + mixed.id, null, 403);
  await call("other", "/ask", { mode: "price", question: q }, 403);
  await call("revoked", "/ask", { mode: "price", question: q }, 403);
  await call(
    "staff",
    "/price-imports",
    form(await xlsx(), "blocked.xlsx", { effectiveFrom: date() }),
    403,
  );
  await call(
    "owner",
    "/ask",
    { mode: "price", question: "x".repeat(33000) },
    413,
  );
  await call("owner", "/price-imports", { a: 1 }, 415);
  await call(
    "owner",
    "/price-imports",
    form(Buffer.alloc(5 * 1024 * 1024 + 1), "big.xlsx", {
      effectiveFrom: date(),
    }),
    413,
  );
  const create = (visibility) =>
    call(
      "owner",
      "/documents",
      { title: "Chính sách bảo hành", category: "bảo hành", visibility },
      2,
    );
  const doc = await create("staff");
  const privateDoc = await create("owner_only");
  const draft = async (d, months, extra) =>
    call(
      "owner",
      "/documents/" + d.id + "/versions",
      form(await docx(months, extra), "warranty.docx"),
      2,
    );
  const path = (d, v) => "/documents/" + d.id + "/versions/" + v.id;
  const publish = async (d, v) => call("owner", path(d, v) + "/publish", {}, 2);
  const getVersion = (d, v, state) =>
    eventually(async () => {
      const r = await call("owner", path(d, v), null, 2);
      return r.status === state ? r : null;
    }, "version " + state);
  const firstV = await draft(doc, 6);
  assert.equal(
    firstV.sections[1].text,
    "Linh kiện: Pin loại A | Thời hạn: 6 tháng",
  );
  await call("staff", path(doc, firstV), null, 404);
  await call("staff", path(doc, firstV) + "/publish", {}, 403);
  await publish(doc, firstV);
  await getVersion(doc, firstV, "published");
  const firstAnswer = await ask("staff", q);
  assert.equal(firstAnswer.document.sources.length, 1);
  assert.equal(firstAnswer.document.sources[0].version, 1);
  assert.match(firstAnswer.document.answer, /6 tháng/);
  assert.equal(firstAnswer.price.quote.totalVnd, 550000);
  await call("other", path(doc, firstV), null, 403);
  const priv = await draft(privateDoc, 99);
  await publish(privateDoc, priv);
  await getVersion(privateDoc, priv, "published");
  await call("staff", path(privateDoc, priv), null, 404);
  const v2 = await draft(doc, 12, "FAIL_ONCE_RAG");
  const staleDraft = await draft(doc, 15);
  await publish(doc, v2);
  await getVersion(doc, v2, "failed");
  assert.match((await ask("staff", q)).document.answer, /6 tháng/);
  await publish(doc, v2);
  await getVersion(doc, v2, "published");
  const a2 = await ask("staff", q);
  assert.equal(a2.document.sources[0].versionId, v2.id);
  assert.match(a2.document.answer, /12 tháng/);
  await call("staff", path(doc, firstV), null, 404);
  await call("owner", path(doc, staleDraft) + "/publish", {}, 409);
  const providerError = await ask("staff", q + " FAIL_GEN_RAG");
  assert.equal(providerError.status, "partial");
  assert.equal(providerError.price.quote.totalVnd, 550000);
  assert.equal(providerError.document.status, "unavailable");
  assert.equal(
    (await ask("staff", "NO_SOURCE_RAG", "document")).document.status,
    "not_found",
  );
  if (browserRun)
    await require("./knowledge-web-smoke.cjs")(
      "http://127.0.0.1:" + gatePort,
      actors,
    );
  await postgres.query(
    "update members set active=false where store=$1 and account=$2",
    [store, actors.staff.id],
  );
  await call("staff", path(doc, v2), null, 403);
  await call("staff", "/ask", { mode: "price", question: q }, 403);
  // Re-run Store startup against this disposable DB to confirm migrations are repeatable.
  const done = once(storeProc, "exit");
  storeProc.kill();
  await done;
  storeProc = start("store", storePort);
  await eventually(async () => {
    const r = await fetch("http://127.0.0.1:" + storePort + "/ready", {
      headers: { "x-internal": internal },
    });
    return r.ok;
  }, "idempotent migration");
  assert.equal((await ask("owner", q, "price")).price.quote.totalVnd, 550000);
  console.log(
    "PASS",
    n,
    "real HTTP assertions; local PostgreSQL + Gateway + Store; provider and identity fixtures, no external calls.",
  );
}
main()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    for (const p of processes)
      if (p.exitCode == null && p.signalCode == null) p.kill();
    if (identity) {
      identity.closeAllConnections();
      await close(identity);
    }
    if (postgres) await postgres.end();
    if (spawned) docker("stop", name);
  });
