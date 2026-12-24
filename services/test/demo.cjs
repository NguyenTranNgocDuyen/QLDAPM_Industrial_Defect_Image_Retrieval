const fs = require("node:fs");
const { encode } = require("../dist/identity");
const common = require("../dist/common");
async function seed() {
  if (
    process.env.DB_HOST ||
    process.env.NODE_ENV === "production" ||
    process.env.ADMIN_EMAIL !== "admin@a.test"
  )
    throw Error("Demo requires local databases and ADMIN_EMAIL=admin@a.test");
  fs.mkdirSync(".local", { recursive: true });
  const file = ".local/demo.json";
  const fixture = {
    password: "123456",
    emails: ["admin", "owner", "staff", "staff2", "owner2", "qa"].map(
      (name) => name + "@a.test",
    ),
  };
  const { password } = fixture;
  const emails = [...fixture.emails];
  await common.connect("identity");
  try {
    await common.transaction(async (client) => {
      const names = [
        "Quản trị Defect",
        "Minh Anh",
        "Quang Huy",
        "Hà Phương",
        "Bảo An",
        "Defect QA",
      ];
      // Rename existing accounts in place so memberships and inspections keep their IDs.
      for (const [i, email] of emails.entries()) {
        const legacy = email.replace("@a.test", "@defect.test");
        const current = await client.query(
          "select id from accounts where email=$1",
          [email],
        );
        if (!current.rowCount)
          await client.query("update accounts set email=$1 where email=$2", [
            email,
            legacy,
          ]);
        await client.query(
          "insert into accounts(name,email,password) values($1,$2,$3) on conflict do nothing",
          [names[i], email, await encode(password)],
        );
      }
      const accounts = (
        await client.query("select id,email from accounts order by created,id")
      ).rows;
      let extra = 0;
      for (const row of accounts) {
        let email = row.email;
        if (!emails.includes(email)) {
          do {
            email = (++extra === 1 ? "qa" : "user" + extra) + "@a.test";
          } while (accounts.some((account) => account.email === email));
        }
        await client.query(
          "update accounts set email=$1,password=$2,password_revision=password_revision+1 where id=$3",
          [email, await encode(password), row.id],
        );
      }
      await client.query("delete from sessions");
      await client.query("delete from challenges");
      fixture.emails = (
        await client.query("select email from accounts order by created,id")
      ).rows.map((row) => row.email);
    });
  } finally {
    await common.db.end();
  }
  fs.writeFileSync(file, JSON.stringify(fixture, null, 2) + "\n", {
    mode: 0o600,
  });
  const base = "http://127.0.0.1:8080/api/";
  async function api(path, body, token) {
    const r = await fetch(base + path, {
      method: body ? "POST" : "GET",
      headers: {
        "content-type": "application/json",
        authorization: token ? "Bearer " + token : "",
      },
      body: body && JSON.stringify(body),
    });
    if (!r.ok) throw Error(path + " " + r.status);
    return r.json();
  }
  const admin = (await api("auth/login", { email: emails[0], password })).token;
  const stores = await api("platform/stores", null, admin);
  for (const [index, name] of [
    [1, "An Phát Mobile"],
    [4, "Bình Minh Tech"],
  ]) {
    if (stores.some((s) => s.name === name)) continue;
    const store = await api(
      "platform/stores",
      { name, email: emails[index] },
      admin,
    );
    if (index === 1) {
      const owner = (await api("auth/login", { email: emails[1], password }))
        .token;
      for (const email of emails.slice(2, 4))
        await api("stores/" + store.id + "/members", { email }, owner);
      await api("auth/logout", {}, owner);
    }
  }
  await api("auth/logout", {}, admin);
  console.log(
    "Demo ready. Open services/.local/demo.json for local credentials.",
  );
}
seed().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
