import test from "node:test";
import assert from "node:assert/strict";
import jwt from "jsonwebtoken";
import { randomBytes } from "node:crypto";
import { createTokenService } from "../../src/services/tokenService.js";
import { createAuthService } from "../../src/services/authService.js";
const alice = "11111111-1111-4111-8111-111111111111";
const options = {
  accessSecret: "test-access-".repeat(5),
  refreshSecret: "test-refresh-".repeat(5),
  encryptionKey: randomBytes(32).toString("base64"),
  issuer: "sepcs-test",
  audience: "sepcs-api",
  accessTtl: 900,
  refreshTtl: 604800,
};
function harness() {
  let now = Math.floor(Date.now() / 1000),
    refreshes = 0;
  const records = new Map();
  const tokens = createTokenService(options, () => now);
  const data = () => ({
    session: {
      access_token: "provider-access-" + refreshes,
      refresh_token: "provider-refresh-" + refreshes,
      expires_at: now + 3600,
    },
    user: { id: alice, email: "driver@example.test" },
  });
  const users = {
    refresh: async () => {
      refreshes++;
      await new Promise((r) => setTimeout(r, 5));
      return { data: data(), error: null };
    },
    logout: async () => ({ error: null }),
  };
  const sessions = {
    create: async (token, id, hash, expires) =>
      records.set(id, {
        id,
        user_id: alice,
        refresh_hash: hash,
        expires_at: expires,
        revoked_at: null,
      }),
    find: async (token, id) => records.get(id),
    rotate: async (token, id, oldHash, newHash) => {
      const row = records.get(id);
      if (!row || row.revoked_at) return false;
      if (row.refresh_hash !== oldHash) {
        row.revoked_at = new Date(now * 1000).toISOString();
        return false;
      }
      row.refresh_hash = newHash;
      return true;
    },
    revoke: async (token, id) => {
      records.get(id).revoked_at = new Date(now * 1000).toISOString();
    },
  };
  return {
    tokens,
    users,
    sessions,
    records,
    data,
    service: createAuthService({
      tokens,
      users,
      sessions,
      clock: () => now * 1000,
    }),
    advance: (seconds) => {
      now += seconds;
    },
    get refreshes() {
      return refreshes;
    },
  };
}
test("Node signs its own JWT and encrypts provider credentials", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const payload = jwt.verify(result.body.access_token, options.accessSecret, {
    algorithms: ["HS256"],
    issuer: options.issuer,
    audience: options.audience,
  });
  assert.equal(payload.sub, alice);
  assert.equal(payload.type, "access");
  assert.equal(JSON.stringify(payload).includes("provider-access-"), false);
  assert.equal(result.body.refresh_token, undefined);
  const verified = await h.service.authenticate(result.body.access_token);
  assert.equal(verified.data.providerToken, "provider-access-0");
});
test("tampering, unsigned JWT and wrong token purpose are rejected", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const access = result.body.access_token;
  assert.throws(
    () => h.tokens.verify(access.slice(0, -3) + "xyz"),
    (e) => e.status === 401,
  );
  assert.throws(
    () => h.tokens.verify(result.refreshToken, "access"),
    (e) => e.status === 401,
  );
  const unsigned = jwt.sign(jwt.decode(access), null, { algorithm: "none" });
  assert.throws(
    () => h.tokens.verify(unsigned),
    (e) => e.status === 401,
  );
});
test("issuer and audience are verified even with a correct signature", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const payload = jwt.decode(result.body.access_token);
  for (const change of [{ iss: "another-app" }, { aud: "another-api" }]) {
    const forged = jwt.sign({ ...payload, ...change }, options.accessSecret, {
      algorithm: "HS256",
    });
    assert.throws(
      () => h.tokens.verify(forged),
      (e) => e.status === 401,
    );
  }
});
test("encrypted credential authentication prevents ciphertext substitution", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const payload = jwt.decode(result.body.access_token);
  payload.provider = payload.provider.slice(0, -4) + "AAAA";
  const forged = jwt.sign(payload, options.accessSecret, {
    algorithm: "HS256",
  });
  assert.throws(
    () => h.tokens.verify(forged),
    (e) => e.status === 401,
  );
});
test("expired access token cannot authorize a request and refresh rotates it", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  h.advance(901);
  await assert.rejects(
    h.service.authenticate(result.body.access_token),
    (e) => e.status === 401,
  );
  const fresh = await h.service.refresh(result.refreshToken);
  assert.notEqual(fresh.body.access_token, result.body.access_token);
  assert.notEqual(fresh.refreshToken, result.refreshToken);
  assert.equal(
    (await h.service.authenticate(fresh.body.access_token)).data.user.id,
    alice,
  );
});
test("simultaneous refresh requests consume the provider refresh once", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const responses = await Promise.all([
    h.service.refresh(result.refreshToken),
    h.service.refresh(result.refreshToken),
  ]);
  assert.equal(h.refreshes, 1);
  assert.equal(responses[0].refreshToken, responses[1].refreshToken);
});
test("replay outside the short retry window revokes the session", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const rotated = await h.service.refresh(result.refreshToken);
  h.advance(3);
  await assert.rejects(
    h.service.refresh(result.refreshToken),
    (e) => e.status === 401,
  );
  await assert.rejects(
    h.service.authenticate(rotated.body.access_token),
    (e) => e.status === 401,
  );
});
test("logout revokes access tokens immediately through the persistent session record", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const identity = await h.service.authenticate(result.body.access_token);
  await h.service.logout(
    identity.data.providerToken,
    identity.data.sessionId,
    result.refreshToken,
    alice,
  );
  await assert.rejects(
    h.service.authenticate(result.body.access_token),
    (e) => e.status === 401,
  );
  await assert.rejects(
    h.service.refresh(result.refreshToken),
    (e) => e.status === 401,
  );
});
test("session state remains authoritative across auth service restarts", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  const restarted = createAuthService({
    tokens: h.tokens,
    users: h.users,
    sessions: h.sessions,
  });
  assert.equal(
    (await restarted.authenticate(result.body.access_token)).data.user.id,
    alice,
  );
  h.records.get(jwt.decode(result.body.access_token).sid).revoked_at =
    new Date().toISOString();
  await assert.rejects(
    restarted.authenticate(result.body.access_token),
    (e) => e.status === 401,
  );
});
test("missing or shared signing keys fail configuration checks", () => {
  assert.throws(
    () =>
      createTokenService({ ...options, accessSecret: "" }).assertConfigured(),
    (e) => e.status === 503,
  );
  assert.throws(
    () =>
      createTokenService({
        ...options,
        refreshSecret: options.accessSecret,
      }).assertConfigured(),
    (e) => e.status === 503,
  );
});

test("session management verifies ownership before revoking a session", async () => {
  const h = harness(),
    result = await h.service.issue(h.data()),
    claims = h.tokens.verify(result.body.access_token);
  assert.equal(
    await h.service.revokeSession(
      claims.providerToken,
      claims.sid,
      "22222222-2222-4222-8222-222222222222",
    ),
    false,
  );
  assert.equal(
    (await h.service.authenticate(result.body.access_token)).data.user.id,
    alice,
  );
  assert.equal(
    await h.service.revokeSession(claims.providerToken, claims.sid, alice),
    true,
  );
  await assert.rejects(
    h.service.authenticate(result.body.access_token),
    (e) => e.status === 401,
  );
});

test("a provider refresh cannot switch the owner of a Node session", async () => {
  const h = harness(),
    result = await h.service.issue(h.data());
  h.users.refresh = async () => ({
    data: { ...h.data(), user: { id: "22222222-2222-4222-8222-222222222222" } },
    error: null,
  });
  await assert.rejects(
    h.service.refresh(result.refreshToken),
    (e) => e.status === 401,
  );
});
