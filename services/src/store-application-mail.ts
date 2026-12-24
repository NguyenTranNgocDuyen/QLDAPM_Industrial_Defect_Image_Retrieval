import { Logger } from "@nestjs/common";
import { db, internal } from "./common";

const logger = new Logger("StoreApplicationMail");

export async function deliverNextApplicationMail() {
  // A lease lets another worker retry if the process stops during delivery.
  const app = (
    await db.query(
      `update store_applications set mail_attempts=mail_attempts+1,mail_due=now()+interval '60 seconds'
     where id=(select id from store_applications where mail_due<=now()
               order by mail_due for update skip locked limit 1)
     returning id,email,name,status,reason,mail_attempts`,
    )
  ).rows[0];
  if (!app) return false;
  try {
    await internal(
      "identity",
      "/internal/store-decision-mail",
      { headers: {} },
      app,
      26000,
    );
    await db.query(
      "update store_applications set mail_sent=now(),mail_due=null where id=$1",
      [app.id],
    );
  } catch {
    const delay = Math.min(3600, 15 * 2 ** Math.min(app.mail_attempts, 8));
    await db.query(
      `update store_applications set mail_due=now()+make_interval(secs => $2)
       where id=$1 and mail_attempts=$3 and mail_sent is null`,
      [app.id, delay, app.mail_attempts],
    );
    logger.warn("Store application email queued for retry");
  }
  return true;
}

export function startApplicationMail() {
  async function run() {
    let next = 3000;
    try {
      if (await deliverNextApplicationMail()) next = 0;
    } catch {
      logger.warn("Store application mail worker temporarily unavailable");
    } finally {
      setTimeout(run, next).unref();
    }
  }
  void run();
}
