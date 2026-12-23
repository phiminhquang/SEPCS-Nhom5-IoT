// Gia lap Supabase bang cach chan globalThis.fetch: khong goi mang that.
// rules: mang { match: (req) => bool, status, body } — luat dau tien khop se tra loi.
import { config } from "../../src/config/env.js";

export function fakeJwt(sub = "11111111-1111-4111-8111-111111111111", ttl = 3600) {
  const enc = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const exp = Math.floor(Date.now() / 1000) + ttl;
  return `${enc({ alg: "HS256", typ: "JWT" })}.${enc({ sub, exp, role: "authenticated" })}.sig`;
}

export function sessionBody(user = { id: "11111111-1111-4111-8111-111111111111", email: "a@b.test" }) {
  return {
    access_token: fakeJwt(user.id),
    refresh_token: "refresh-1",
    expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600,
    token_type: "bearer",
    user,
  };
}

export function installSupabaseFake(t, rules = []) {
  const saved = { url: config.url, key: config.key, serviceKey: config.serviceKey, fetch: globalThis.fetch };
  config.url = "http://supabase.test";
  config.key = "anon-key";
  config.serviceKey = "service-key";
  const calls = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url);
    const headers = new Headers(init.headers || {});
    const req = {
      method: (init.method || "GET").toUpperCase(),
      path: url.pathname,
      search: url.search,
      accept: headers.get("accept") || "",
      body: init.body ? JSON.parse(init.body) : undefined,
      headers,
    };
    calls.push(req);
    const rule = rules.find((r) => r.match(req));
    let status = 200;
    let body = req.path.startsWith("/rest/v1/rpc/") ? { ok: true } : [];
    if (rule) {
      status = rule.status ?? 200;
      body = typeof rule.body === "function" ? rule.body(req) : rule.body;
    } else if (req.accept.includes("vnd.pgrst.object")) {
      body = { id: "x" };
    }
    if (rule?.throws) throw new Error("network down");
    return new Response(body === null ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
  };
  t.after(() => {
    Object.assign(config, { url: saved.url, key: saved.key, serviceKey: saved.serviceKey });
    globalThis.fetch = saved.fetch;
  });
  return calls;
}

export const rpcIs = (name) => (req) => req.path === `/rest/v1/rpc/${name}`;
export const tableIs = (name) => (req) => req.path === `/rest/v1/${name}`;
export const authIs = (suffix) => (req) => req.path === `/auth/v1/${suffix}`;
export const pgError = (code, message = "error") => ({ code, message, details: null, hint: null });
