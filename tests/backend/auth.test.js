import { authService } from "../../src/services/authService.js";
import test, { mock } from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import { createApp } from "../../src/app.js";
import { createDeviceState } from "../../src/models/deviceState.js";
import { userModel } from "../../src/models/userModel.js";
import { createPhotoStore } from "../../src/models/cameraPhotoModel.js";
const mqtt = {
  connected: () => false,
  state: createDeviceState(),
  publish: () => {
    throw Error("must not send");
  },
};
const app = createApp(mqtt);
test("signup uses Joi before calling the provider", async (t) => {
  const configured = mock.method(authService, "ensureConfigured", () => {});
  t.after(() => configured.mock.restore());
  const stub = mock.method(userModel, "signup", async () => ({
    data: { session: null },
    error: null,
  }));
  t.after(() => stub.mock.restore());
  const invalid = await request(app).post("/api/auth/signup").send({
    email: "bad",
    password: "secret1",
    confirm_password: "different",
    full_name: "Driver",
    role: "admin",
  });
  assert.equal(invalid.status, 400);
  assert.equal(stub.mock.callCount(), 0);
  assert.equal(JSON.stringify(invalid.body).includes("secret1"), false);
  const valid = await request(app).post("/api/auth/signup").send({
    email: "driver@example.test",
    password: "secret1",
    confirm_password: "secret1",
    full_name: "Driver",
  });
  assert.equal(valid.status, 201);
  assert.equal(stub.mock.callCount(), 1);
});
test("recovery response does not expose account existence", async (t) => {
  const stub = mock.method(userModel, "recover", async () => ({ error: null }));
  t.after(() => stub.mock.restore());
  const result = await request(app)
    .post("/api/auth/forgot-password")
    .send({ email: "unknown@example.test" });
  assert.equal(result.status, 200);
  assert.match(result.body.message, /Nếu email đã đăng ký/);
});
test("callback never accepts an unverified provider session", async (t) => {
  const configured = mock.method(authService, "ensureConfigured", () => {});
  t.after(() => configured.mock.restore());
  const stub = mock.method(userModel, "restore", async () => ({
    data: null,
    error: Error("invalid"),
  }));
  t.after(() => stub.mock.restore());
  const result = await request(app)
    .post("/api/auth/callback")
    .send({ access_token: "invalid", refresh_token: "invalid" });
  assert.equal(result.status, 401);
  assert.equal(result.body.access_token, undefined);
});
test("password change requires authentication and Joi password confirmation", async (t) => {
  assert.equal(
    (
      await request(app).post("/api/auth/password").send({
        password: "secret1",
        confirm_password: "secret1",
      })
    ).status,
    401,
  );
  const stub = mock.method(authService, "authenticate", async () => ({
    data: { user: { id: "user1" } },
    error: null,
  }));
  t.after(() => stub.mock.restore());
  const result = await request(app)
    .post("/api/auth/password")
    .set("Authorization", "Bearer valid")
    .send({
      password: "secret1",
      confirm_password: "mismatch",
    });
  assert.equal(result.status, 400);
});
test("profile validation prevents self promotion", async (t) => {
  const stub = mock.method(authService, "authenticate", async () => ({
    data: { user: { id: "user1" } },
    error: null,
  }));
  t.after(() => stub.mock.restore());
  const result = await request(app)
    .patch("/api/profile")
    .set("Authorization", "Bearer valid")
    .send({
      full_name: "Driver",
      notify_email: false,
      alert_email: "",
      watched_slot: "ALL",
      role: "admin",
    });
  assert.equal(result.status, 400);
});
test("new administrative endpoints reject normal users", async (t) => {
  const verify = mock.method(authService, "authenticate", async () => ({
    data: { user: { id: "user1" } },
    error: null,
  }));
  const role = mock.method(userModel, "findRole", async () => ({
    data: { role: "user" },
    error: null,
  }));
  t.after(() => {
    verify.mock.restore();
    role.mock.restore();
  });
  for (const path of [
    "/api/commands",
    "/api/users",
    "/api/camera/photos",
    "/api/safety/export",
  ])
    assert.equal(
      (await request(app).get(path).set("Authorization", "Bearer valid"))
        .status,
      403,
    );
});
test("camera store restricts slot count and accepts only image data URLs", () => {
  const store = createPhotoStore();
  assert.equal(
    store.ingest({ slotId: "A01", imageDataUrl: "javascript:alert(1)" }),
    false,
  );
  assert.equal(
    store.ingest({
      slotId: "A01",
      imageDataUrl: "data:image/jpeg;base64,YWJj",
    }),
    true,
  );
  assert.equal(store.list().length, 1);
  store.ingest({ slotId: "A01", cleared: true });
  assert.equal(store.list().length, 0);
  assert.equal(store.ingest({ slotId: "A05" }), false);
});

test("administrative review checks live device state before updating a command", async (t) => {
  const { commandModel } = await import("../../src/models/commandModel.js");
  const { telemetry } = await import("./fixtures.js");
  const verify = mock.method(authService, "authenticate", async () => ({
    data: { user: { id: "admin" } },
    error: null,
  }));
  const role = mock.method(userModel, "findRole", async () => ({
    data: { role: "admin" },
    error: null,
  }));
  const id = "33333333-3333-4333-8333-333333333333";
  const list = mock.method(commandModel, "list", async () => [
    {
      id,
      dispatch_state: "UNKNOWN",
      payload: { slotId: "A01", pillarState: "STOP" },
    },
  ]);
  const review = mock.method(commandModel, "review", async () => ({
    id,
    dispatch_state: "REVIEWED",
  }));
  t.after(() => {
    verify.mock.restore();
    role.mock.restore();
    list.mock.restore();
    review.mock.restore();
  });
  const state = createDeviceState();
  const payload = telemetry();
  state.ingest(payload);
  const app = createApp({ state, connected: () => true });
  const body = {
    commandId: id,
    expected: "UNKNOWN",
    note: "Đã kiểm tra trực tiếp",
  };
  assert.equal(
    (
      await request(app)
        .post("/api/commands/review")
        .set("Authorization", "Bearer admin")
        .send(body)
    ).status,
    200,
  );
  payload.slots[0].chargePower = 100;
  payload.slots[0].occupied = true;
  payload.slots[0].status = "CHARGING";
  state.ingest(payload);
  assert.equal(
    (
      await request(app)
        .post("/api/commands/review")
        .set("Authorization", "Bearer admin")
        .send(body)
    ).status,
    409,
  );
  assert.equal(review.mock.callCount(), 1);
});
