import test, { mock } from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import jwt from "jsonwebtoken";
import { randomBytes } from "node:crypto";
import { createApp } from "../../src/app.js";
import { createDeviceState } from "../../src/models/deviceState.js";
import { userModel } from "../../src/models/userModel.js";
import {
  authService,
  createAuthService,
} from "../../src/services/authService.js";
import { createTokenService } from "../../src/services/tokenService.js";
const uid = "11111111-1111-4111-8111-111111111111";
function wire(t) {
  let now = Math.floor(Date.now() / 1000),
    refreshes = 0;
  const rows = new Map();
  const settings = {
    accessSecret: "http-test-access-".repeat(4),
    refreshSecret: "http-test-refresh-".repeat(4),
    encryptionKey: randomBytes(32).toString("base64"),
    issuer: "sepcs-http",
    audience: "sepcs-api",
    accessTtl: 900,
    refreshTtl: 604800,
  };
  const data = () => ({
    user: { id: uid, email: "driver@example.test" },
    session: {
      access_token: "private-provider-access-" + refreshes,
      refresh_token: "private-provider-refresh-" + refreshes,
      expires_at: now + 3600,
    },
  });
  const users = {
    refresh: async () => {
      refreshes++;
      return { data: data(), error: null };
    },
    logout: async () => ({ error: null }),
  };
  const sessions = {
    create: async (token, id, hash, expires) =>
      rows.set(id, {
        user_id: uid,
        refresh_hash: hash,
        expires_at: expires,
        revoked_at: null,
      }),
    find: async (token, id) => rows.get(id),
    rotate: async (token, id, oldHash, newHash) => {
      const row = rows.get(id);
      if (!row || row.revoked_at || row.refresh_hash !== oldHash) return false;
      row.refresh_hash = newHash;
      return true;
    },
    revoke: async (token, id) => {
      rows.get(id).revoked_at = new Date().toISOString();
    },
  };
  const service = createAuthService({
    tokens: createTokenService(settings, () => now),
    users,
    sessions,
    clock: () => now * 1000,
  });
  for (const name of [
    "ensureConfigured",
    "issue",
    "authenticate",
    "refresh",
    "logout",
    "revokeSession",
    "refreshProviderToken",
    "accessProviderToken",
  ]) {
    const stub = mock.method(authService, name, (...args) =>
      service[name](...args),
    );
    t.after(() => stub.mock.restore());
  }
  const signin = mock.method(userModel, "signIn", async () => ({
    data: data(),
    error: null,
  }));
  t.after(() => signin.mock.restore());
  const app = createApp({ state: createDeviceState(), connected: () => false });
  return {
    app,
    settings,
    data,
    advance: (n) => {
      now += n;
    },
    get refreshes() {
      return refreshes;
    },
  };
}
const credentials = { email: "driver@example.test", password: "password123" };
test("login returns a Node-signed access JWT and an HttpOnly refresh cookie", async (t) => {
  const h = wire(t),
    agent = request.agent(h.app);
  const r = await agent.post("/api/auth/login").send(credentials);
  assert.equal(r.status, 200);
  assert.equal(r.body.refresh_token, undefined);
  assert.equal(r.body.token_type, "Bearer");
  assert.equal(
    jwt.verify(r.body.access_token, h.settings.accessSecret, {
      issuer: h.settings.issuer,
      audience: h.settings.audience,
      algorithms: ["HS256"],
    }).sub,
    uid,
  );
  assert.match(r.headers["set-cookie"][0], /HttpOnly/);
  assert.match(r.headers["set-cookie"][0], /Path=\/api\/auth/);
  assert.match(r.headers["set-cookie"][0], /SameSite=Lax/);
  assert.equal(JSON.stringify(r.body).includes("private-provider-"), false);
  assert.equal(
    (
      await agent
        .get("/api/auth/me")
        .set("Authorization", "Bearer " + r.body.access_token)
    ).status,
    200,
  );
});
test("refresh requires the cookie and rejects legacy JSON refresh tokens", async (t) => {
  const h = wire(t);
  assert.equal(
    (await request(h.app).post("/api/auth/refresh").send({})).status,
    401,
  );
  assert.equal(
    (
      await request(h.app)
        .post("/api/auth/refresh")
        .send({ refresh_token: "old-token" })
    ).status,
    400,
  );
});
test("a page reload can recover a fresh access JWT using only the cookie", async (t) => {
  const h = wire(t),
    agent = request.agent(h.app);
  await agent.post("/api/auth/login").send(credentials);
  const refreshed = await agent.post("/api/auth/refresh").send({});
  assert.equal(refreshed.status, 200);
  assert.ok(refreshed.body.access_token);
  assert.equal(refreshed.body.refresh_token, undefined);
  assert.equal(h.refreshes, 1);
});
test("expired access refreshes and logout revokes all access JWTs for the session", async (t) => {
  const h = wire(t),
    agent = request.agent(h.app);
  const login = await agent.post("/api/auth/login").send(credentials);
  h.advance(901);
  assert.equal(
    (
      await agent
        .get("/api/auth/me")
        .set("Authorization", "Bearer " + login.body.access_token)
    ).status,
    401,
  );
  const refreshed = await agent.post("/api/auth/refresh").send({});
  assert.equal(refreshed.status, 200);
  const logout = await agent
    .post("/api/auth/logout")
    .set("Authorization", "Bearer " + refreshed.body.access_token)
    .send({});
  assert.equal(logout.status, 200);
  assert.match(logout.headers["set-cookie"][0], /Expires=Thu, 01 Jan 1970/);
  assert.equal(
    (
      await agent
        .get("/api/auth/me")
        .set("Authorization", "Bearer " + refreshed.body.access_token)
    ).status,
    401,
  );
  assert.equal((await agent.post("/api/auth/refresh").send({})).status, 401);
});
test("cross-origin refresh attempts are rejected before rotation", async (t) => {
  const h = wire(t),
    agent = request.agent(h.app);
  await agent.post("/api/auth/login").send(credentials);
  const result = await agent
    .post("/api/auth/refresh")
    .set("Origin", "https://untrusted.example")
    .send({});
  assert.equal(result.status, 403);
  assert.equal(h.refreshes, 0);
});

test("signup can issue a Node JWT when provider email confirmation is disabled", async (t) => {
  const h = wire(t);
  const signup = mock.method(userModel, "signup", async () => ({
    data: h.data(),
    error: null,
  }));
  t.after(() => signup.mock.restore());
  const result = await request(h.app)
    .post("/api/auth/signup")
    .send({
      ...credentials,
      full_name: "Driver",
      confirm_password: credentials.password,
    });
  assert.equal(result.status, 201);
  assert.equal(
    jwt.verify(result.body.access_token, h.settings.accessSecret, {
      issuer: h.settings.issuer,
      audience: h.settings.audience,
      algorithms: ["HS256"],
    }).sub,
    uid,
  );
  assert.equal(result.body.refresh_token, undefined);
  assert.match(result.headers["set-cookie"][0], /HttpOnly/);
});
test("password change uses server-side provider credentials and returns only a Node access JWT", async (t) => {
  const h = wire(t),
    agent = request.agent(h.app);
  const login = await agent.post("/api/auth/login").send(credentials);
  let providerTokens;
  const update = mock.method(
    userModel,
    "changePassword",
    async (tokens, password, userId) => {
      providerTokens = tokens;
      assert.equal(password, "new-password-123");
      assert.equal(userId, uid);
      return { error: null };
    },
  );
  t.after(() => update.mock.restore());
  const result = await agent
    .post("/api/auth/password")
    .set("Authorization", "Bearer " + login.body.access_token)
    .send({
      password: "new-password-123",
      confirm_password: "new-password-123",
    });
  assert.equal(result.status, 200);
  assert.match(providerTokens.access_token, /^private-provider-access-/);
  assert.match(providerTokens.refresh_token, /^private-provider-refresh-/);
  assert.equal(result.body.refresh_token, undefined);
  assert.equal(
    JSON.stringify(result.body).includes("private-provider-"),
    false,
  );
  assert.ok(
    jwt.verify(result.body.access_token, h.settings.accessSecret, {
      algorithms: ["HS256"],
    }).sid,
  );
});
