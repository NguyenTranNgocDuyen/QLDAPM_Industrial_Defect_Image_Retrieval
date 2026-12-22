import { NestExpressApplication } from "@nestjs/platform-express";
import { Request, Response, NextFunction, static as serve } from "express";
import { randomUUID } from "node:crypto";
import { request } from "node:http";
import { resolve } from "node:path";
import { rateLimit } from "express-rate-limit";
import helmet from "helmet";
import { env, address, Service, worker } from "./common";
import { envelopeLimit } from "./knowledge-files";

async function probe(url: string, internal = false) {
  try {
    const response = await fetch(url, {
      headers: internal ? { "x-internal": env.INTERNAL_KEY! } : {},
      redirect: "error",
      signal: AbortSignal.timeout(2500),
    });
    const data = (await response.json()) as any;
    return response.ok && data.status === (internal ? "UP" : "ready");
  } catch {
    return false;
  }
}
export function gateway(app: NestExpressApplication) {
  app.use(
    helmet({ contentSecurityPolicy: false, crossOriginEmbedderPolicy: false }),
  );
  app.use("/api", rateLimit({ windowMs: 60000, limit: 240 }));
  app.use("/api/auth/login", rateLimit({ windowMs: 60000, limit: 15 }));
  app.use((req: Request, res: Response, next: NextFunction) => {
    if (!req.path.startsWith("/api/")) return next();
    const id = randomUUID();
    res.set({ "Cache-Control": "no-store", "X-Request-Id": id });
    res.once("finish", () =>
      console.log(id, req.method, req.path.split("/")[2], res.statusCode),
    );
    if (req.path === "/api/health") {
      Promise.all([
        probe(address("identity") + "/ready", true),
        probe(address("store") + "/ready", true),
        probe(address("inspection") + "/ready", true),
        probe(worker("phone") + "/health"),
        probe(worker("keyboard") + "/health"),
      ]).then(([identity, store, inspection, phone, keyboard]) => {
        const up = identity && store && inspection;
        res.status(up ? 200 : 503).json({
          status: up ? "UP" : "DOWN",
          identity,
          store,
          inspection,
          phone,
          keyboard,
        });
      });
      return;
    }
    const group = req.path.split("/")[2];
    const service: Service | undefined =
      group === "auth"
        ? "identity"
        : ["me", "stores", "platform"].includes(group)
          ? "store"
          : [
                "detections",
                "scans",
                "tasks",
                "receipts",
                "notifications",
                "damage-assets",
                "keyboard-inspections",
                "overview",
              ].includes(group)
            ? "inspection"
            : undefined;
    if (
      !service ||
      !req.originalUrl.startsWith("/api/") ||
      !/^\/api\/[a-zA-Z0-9_./-]+$/.test(req.path) ||
      req.path.includes("..") ||
      (!["GET", "POST", "PATCH"].includes(req.method) &&
        !(req.method === "DELETE" &&
          (/^\/api\/stores\/[0-9a-f-]{36}\/knowledge\/(?:documents|price-groups|price-imports)\/[0-9a-f-]{36}$/.test(req.path) ||
            /^\/api\/notifications\/devices\/[0-9a-f-]{36}$/.test(req.path))))
    ) {
      res.sendStatus(404);
      return;
    }
    if (service !== "identity" && !req.headers.authorization) {
      res.status(401).json({ message: "Vui lòng đăng nhập." });
      return;
    }
    const length = Number(req.headers["content-length"] || 0);
    const knowledgeUpload =
      service === "store" &&
      req.method === "POST" &&
      /^\/api\/stores\/[0-9a-f-]{36}\/knowledge\/(?:price-imports|price-groups\/[0-9a-f-]{36}\/imports|documents\/[0-9a-f-]{36}\/versions)$/.test(
        req.path,
      );
    if (
      knowledgeUpload &&
      !/^multipart\/form-data\s*;.*\bboundary=/i.test(
        req.headers["content-type"] || "",
      )
    ) {
      res.sendStatus(415);
      return;
    }
    if (
      !Number.isSafeInteger(length) ||
      length < 0 ||
      (!knowledgeUpload && req.headers["transfer-encoding"]) ||
      length >
        (knowledgeUpload
          ? envelopeLimit
          : service === "inspection"
            ? 26 * 1024 * 1024
            : 32768)
    ) {
      res.sendStatus(413);
      return;
    }
    const routeService = service;
    function forward(body?: Buffer) {
      const upstream = request(
        address(routeService) + req.originalUrl.slice(4),
        {
          method: req.method,
          headers: {
            "x-internal": env.INTERNAL_KEY!,
            "x-client-ip": req.ip || "local",
            "x-request-id": id,
            authorization: req.headers.authorization || "",
            "content-type": req.headers["content-type"] || "application/json",
            "content-length": body?.length ?? length,
          },
          timeout: service === "inspection" ? 350000 : 30000,
        },
        (r) => {
          res
            .status(r.statusCode || 502)
            .type(r.headers["content-type"] || "application/json");
          r.on("error", () => res.destroy());
          r.pipe(res);
        },
      );
      upstream.on("timeout", () => upstream.destroy());
      upstream.on("error", () => {
        if (!res.headersSent)
          res.status(503).json({ message: "Không kết nối được dịch vụ." });
        else res.destroy();
      });
      req.on("aborted", () => upstream.destroy());
      res.once("close", () => {
        if (!res.writableFinished) upstream.destroy();
      });
      if (body) upstream.end(body);
      else req.pipe(upstream);
    }
    if (!knowledgeUpload) {
      forward();
      return;
    }
    // Flutter Web may omit Content-Length. Bound the envelope before forwarding.
    let size = 0,
      overflow = false;
    const parts: Buffer[] = [];
    req.on("error", () => {
      if (!res.headersSent) res.sendStatus(400);
    });
    req.on("data", (chunk: Buffer) => {
      if (overflow) return;
      size += chunk.length;
      if (size > envelopeLimit) {
        overflow = true;
        parts.length = 0;
        res.sendStatus(413);
      } else parts.push(chunk);
    });
    req.on("end", () => {
      if (!overflow && !req.aborted && !res.headersSent)
        forward(Buffer.concat(parts, size));
    });
  });
  app.use(
    serve(resolve(env.WEB_DIR || "../app/build/web"), { index: "index.html" }),
  );
}
