import test, { mock } from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import { createApp } from "../../src/app.js";
import { createDeviceState } from "../../src/models/deviceState.js";
import { userModel } from "../../src/models/userModel.js";
import { authService } from "../../src/services/authService.js";
import { authFailure } from "../../src/services/authErrorService.js";
const credentials = {
  email: "driver@example.test",
  password: "secret123",
  confirm_password: "secret123",
  full_name: "Driver",
};
function harness(t) {
  mock.method(authService, "ensureConfigured", () => {});
  t.after(() => mock.restoreAll());
  return createApp({
    state: createDeviceState(),
    connected: () => false,
    publish: () => {
      throw Error("unexpected");
    },
  });
}
test("a repeated signup resumes only after provider password verification", async (t) => {
  const app = harness(t);
  const session = { access_token: "provider-token" },
    user = {
      id: "11111111-1111-4111-8111-111111111111",
      email: credentials.email,
    };
  mock.method(userModel, "signup", async () => ({
    data: null,
    error: { code: "user_already_exists", status: 422 },
  }));
  const signIn = mock.method(userModel, "signIn", async (input) => {
    assert.deepEqual(input, {
      email: credentials.email,
      password: credentials.password,
    });
    return { data: { session, user }, error: null };
  });
  mock.method(authService, "issue", async (data) => {
    assert.equal(data.user.id, user.id);
    return {
      body: { access_token: "node-token", user },
      refreshToken: "node-refresh",
      sessionExpires: Math.floor(Date.now() / 1000) + 3600,
    };
  });
  const r = await request(app).post("/api/auth/signup").send(credentials);
  assert.equal(r.status, 200);
  assert.equal(r.body.access_token, "node-token");
  assert.match(r.body.message, /đã tồn tại/);
  assert.equal(signIn.mock.callCount(), 1);
  assert.ok(r.headers["set-cookie"][0].includes("HttpOnly"));
});
test("wrong passwords cannot resume an existing account", async (t) => {
  const app = harness(t);
  mock.method(userModel, "signup", async () => ({
    error: { code: "user_already_exists", status: 422 },
  }));
  mock.method(userModel, "signIn", async () => ({
    data: null,
    error: { code: "invalid_credentials", status: 400 },
  }));
  const issue = mock.method(authService, "issue", async () => {
    throw Error("must not issue");
  });
  const r = await request(app).post("/api/auth/signup").send(credentials);
  // Tên đăng nhập đã thuộc người khác: báo "đã có người dùng" (409), không mở phiên
  assert.equal(r.status, 409);
  assert.equal(r.body.code, "ACCOUNT_EXISTS");
  assert.match(r.body.error, /đã có người dùng/);
  assert.equal(issue.mock.callCount(), 0);
  assert.equal(r.headers["set-cookie"], undefined);
});
test("partial signup explains that account creation succeeded before session storage failed", async (t) => {
  const app = harness(t);
  mock.method(userModel, "signup", async () => ({
    data: { user: { id: "test" }, session: { access_token: "provider" } },
    error: null,
  }));
  mock.method(authService, "issue", async () => {
    throw Object.assign(new Error("Chưa cài migration 006 cho phiên JWT"), {
      status: 503,
    });
  });
  const r = await request(app).post("/api/auth/signup").send(credentials);
  assert.equal(r.status, 503);
  assert.equal(r.body.code, "SESSION_SETUP_FAILED");
  assert.match(r.body.error, /Tài khoản đã được tạo hoặc xác thực/);
  assert.match(r.body.error, /migration 006/);
  assert.equal(r.headers["set-cookie"], undefined);
});
test("auth failures preserve actionable provider categories without exposing provider secrets", () => {
  const table = [
    ["email_not_confirmed", 403, "EMAIL_NOT_CONFIRMED"],
    ["signup_disabled", 403, "SIGNUP_DISABLED"],
    ["over_email_send_rate_limit", 429, "EMAIL_RATE_LIMIT"],
    ["weak_password", 400, "WEAK_PASSWORD"],
    ["email_address_not_authorized", 400, "EMAIL_NOT_AUTHORIZED"],
  ];
  for (const [code, status, expected] of table) {
    const result = authFailure({
      code,
      status,
      message: "DO_NOT_LEAK_PASSWORD_OR_PROVIDER_HEADERS",
    });
    assert.equal(result.status, status);
    assert.equal(result.code, expected);
    assert.equal(JSON.stringify(result).includes("DO_NOT_LEAK"), false);
  }
  assert.equal(
    authFailure({
      code: "unexpected_failure",
      status: 500,
      message: "Database error saving new user",
    }).code,
    "AUTH_DATABASE_ERROR",
  );
  assert.equal(
    authFailure({ status: 401, message: "Invalid API key: SECRET" }).code,
    "AUTH_PROVIDER_CONFIG",
  );
});
test("unconfirmed account login gets verification instructions", async (t) => {
  const app = harness(t);
  mock.method(userModel, "signIn", async () => ({
    error: { code: "email_not_confirmed", status: 400 },
  }));
  const r = await request(app)
    .post("/api/auth/login")
    .send({ email: credentials.email, password: credentials.password });
  assert.equal(r.status, 403);
  assert.equal(r.body.code, "EMAIL_NOT_CONFIRMED");
});
