// Controller, userModel, cameraService, authOrigin: goi truc tiep voi req/res gia, Supabase / Hub gia lap qua fetch.
import test, { mock } from "node:test";
import assert from "node:assert/strict";
import { installSupabaseFake, rpcIs, tableIs, authIs, pgError, sessionBody } from "./supabaseFake.js";
import { config } from "../../src/config/env.js";
import { alerts, readAlert } from "../../src/controllers/alertController.js";
import { users, setRole } from "../../src/controllers/adminUserController.js";
import { list as historyList, exportCsv } from "../../src/controllers/historyController.js";
import { getProfile, updateProfile } from "../../src/controllers/profileController.js";
import { parkingController } from "../../src/controllers/parkingController.js";
import { commandController } from "../../src/controllers/commandController.js";
import { userModel } from "../../src/models/userModel.js";
import { cameraRequest } from "../../src/services/cameraService.js";
import { authOrigin } from "../../src/middlewares/authOrigin.js";

function fakeRes() {
  const res = { statusCode: 200, headers: {}, body: undefined };
  res.status = (c) => ((res.statusCode = c), res);
  res.json = (b) => ((res.body = b), res);
  res.send = (b) => ((res.body = b), res);
  res.setHeader = (k, v) => (res.headers[k] = v);
  return res;
}

test("alertController + adminUserController", async (t) => {
  const calls = installSupabaseFake(t, [{ match: rpcIs("sepcs_user_alerts"), body: [{ id: 9 }] }, { match: rpcIs("sepcs_admin_users"), body: [{ id: "u" }] }]);
  let res = fakeRes();
  await alerts({ token: "tk" }, res);
  assert.deepEqual(res.body, { data: [{ id: 9 }] });
  res = fakeRes();
  await readAlert({ token: "tk", body: { eventId: 9 } }, res);
  assert.deepEqual(res.body, { ok: true });
  res = fakeRes();
  await users({ token: "tk", validated: { query: { q: "" } } }, res);
  assert.deepEqual(res.body, { data: [{ id: "u" }] });
  res = fakeRes();
  await setRole({ token: "tk", body: { userId: "u", role: "admin" } }, res);
  assert.deepEqual(res.body, { ok: true });
  assert.ok(calls.some((c) => c.path.endsWith("sepcs_set_user_role")));
});

test("historyController: list va xuat CSV 1000 dong", async (t) => {
  const calls = installSupabaseFake(t, [{ match: rpcIs("sepcs_search_history"), body: { data: [{ slot_id: "A01", energy_kwh: 1.5 }], total: 1 } }]);
  let res = fakeRes();
  await historyList("charging")({ token: "tk", validated: { query: { q: "" } } }, res);
  assert.equal(res.body.total, 1);
  res = fakeRes();
  await exportCsv("charging")({ token: "tk", validated: { query: { limit: 5, offset: 3 } } }, res);
  assert.match(res.headers["Content-Type"], /text\/csv/);
  assert.match(res.headers["Content-Disposition"], /sepcs-charging\.csv/);
  assert.match(res.body, /A01/);
  assert.equal(calls[1].body.p_limit, 1000);
  assert.equal(calls[1].body.p_offset, 0);
});

test("profileController: doc, cap nhat, du lieu sai va loi Supabase", async (t) => {
  const profile = { id: "u", email: "a@b.test", full_name: "A", role: "user" };
  let fail = false;
  installSupabaseFake(t, [
    { match: (r) => tableIs("user_profiles")(r) && r.method === "PATCH", status: 200, body: (r) => (fail ? pgError("XX000") : []) },
    { match: (r) => tableIs("user_profiles")(r) && fail, status: 500, body: pgError("XX000") },
    { match: tableIs("user_profiles"), body: profile },
  ]);
  const req = { token: "tk", user: { id: "u" } };
  let res = fakeRes();
  await getProfile(req, res);
  assert.deepEqual(res.body, { profile });
  res = fakeRes();
  await updateProfile({ ...req, body: { bad: 1 } }, res);
  assert.equal(res.statusCode, 400);
  res = fakeRes();
  await updateProfile({ ...req, body: { full_name: "B", notify_email: true, alert_email: "", watched_slot: "A01" } }, res);
  assert.deepEqual(res.body, { profile });
  fail = true;
  await assert.rejects(getProfile(req, fakeRes()), (e) => e.status === 502);
});

test("parkingController: kiem tra dau vao truoc khi goi service", async () => {
  const seen = [];
  const service = new Proxy({}, { get: (_, name) => async (...args) => (seen.push(name), name === "execute" ? { commandId: args[0] === "start-session" ? "c" : null } : { ok: name }) });
  const c = parkingController(service);
  let res = fakeRes();
  await c.publicSummary({}, res);
  assert.deepEqual(res.body, { ok: "publicSummary" });
  res = fakeRes();
  await c.reportMisaligned({ body: { slotId: "A09" } }, res);
  assert.equal(res.statusCode, 400);
  res = fakeRes();
  await c.reportMisaligned({ body: { slotId: "A01" } }, res);
  assert.equal(res.statusCode, 200);
  res = fakeRes();
  await c.executeGuest("start-session")({ body: { slotId: "X" } }, res);
  assert.equal(res.statusCode, 400);
  res = fakeRes();
  await c.executeGuest("start-session")({ body: { slotId: "A01", requestId: "11111111-1111-4111-8111-111111111111" } }, res);
  assert.equal(res.statusCode, 202);
  res = fakeRes();
  await c.bootstrap({ token: "tk" }, res);
  assert.deepEqual(res.body, { ok: "bootstrap" });
  res = fakeRes();
  await c.setTargetSoc({ body: { slotId: "A01", targetSoc: 75 } }, res);
  assert.equal(res.statusCode, 400);
  res = fakeRes();
  await c.setTargetSoc({ body: { slotId: "A01", targetSoc: 80 }, token: "tk" }, res);
  assert.equal(res.statusCode, 202);
  res = fakeRes();
  await c.execute("reserve")({ body: {} }, res);
  assert.equal(res.statusCode, 400);
  const good = { slotId: "A02", requestId: "11111111-1111-4111-8111-111111111112", targetSoc: 90 };
  res = fakeRes();
  await c.execute("start-session")({ body: good, token: "tk" }, res);
  assert.equal(res.statusCode, 202);
  res = fakeRes();
  await c.execute("reserve")({ body: good, token: "tk" }, res);
  assert.equal(res.statusCode, 200);
  assert.deepEqual(seen, ["publicSummary", "reportMisaligned", "executeGuest", "bootstrap", "setTargetSoc", "execute", "execute"]);
});

test("commandController.review: khong tim thay / thiet bi offline / chua khop / khop", async (t) => {
  installSupabaseFake(t, [
    { match: rpcIs("sepcs_admin_commands"), body: [{ id: "c1", payload: { gate: "OPEN" } }] },
    { match: rpcIs("sepcs_review_command"), body: { reviewed: true } },
  ]);
  let device = { online: false, payload: {} };
  const ctl = commandController({ state: { snapshot: () => device } });
  const req = (id) => ({ token: "tk", body: { commandId: id, expected: "x", note: "n" } });
  let res = fakeRes();
  await ctl.list({ token: "tk" }, res);
  assert.equal(res.body.data.length, 1);
  res = fakeRes();
  await ctl.review(req("zz"), res);
  assert.equal(res.statusCode, 404);
  res = fakeRes();
  await ctl.review(req("c1"), res);
  assert.equal(res.statusCode, 409);
  device = { online: true, payload: { actuators: { gate: "CLOSED" } } };
  res = fakeRes();
  await ctl.review(req("c1"), res);
  assert.equal(res.statusCode, 409);
  device = { online: true, payload: { actuators: { gate: "OPEN" } } };
  res = fakeRes();
  await ctl.review(req("c1"), res);
  assert.deepEqual(res.body, { data: { reviewed: true } });
});

test("userModel: dang nhap, lam moi, xac minh, ho so", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: (r) => authIs("token")(r), body: sessionBody() },
    { match: authIs("user"), body: sessionBody().user },
    { match: tableIs("user_profiles"), body: { role: "admin" } },
  ]);
  const a = await userModel.signIn({ email: "driver01", password: "secret12" });
  assert.equal(a.error, null);
  assert.equal(calls[0].body.email.endsWith("@"), false);
  assert.match(calls[0].search, /grant_type=password/);
  const r = await userModel.refresh("refresh-1");
  assert.equal(r.error, null);
  assert.match(calls[1].search, /grant_type=refresh_token/);
  const v = await userModel.verify("tk");
  assert.equal(v.data.user.id, sessionBody().user.id);
  assert.equal((await userModel.findRole("tk", "u")).data.role, "admin");
  await userModel.findProfile("tk", "u");
  await userModel.updateProfile("tk", "u", { full_name: "X" });
  assert.ok(calls.some((c) => c.method === "PATCH"));
});

test("userModel.signup: email that, ten dang nhap khi bat / tat xac nhan email, loi settings", async (t) => {
  let settings = { status: 200, body: { mailer_autoconfirm: true } };
  const calls = installSupabaseFake(t, [
    { match: authIs("settings"), status: 200, body: () => settings.body },
    { match: authIs("signup"), body: sessionBody() },
  ]);
  await userModel.signup({ email: "a@b.test", password: "secret12", full_name: "A" });
  assert.equal(calls.filter((c) => c.path.endsWith("settings")).length, 0);
  await userModel.signup({ email: "driver01", password: "secret12", full_name: "A" });
  settings = { body: { mailer_autoconfirm: false } };
  await assert.rejects(userModel.signup({ email: "driver01", password: "secret12", full_name: "A" }), (e) => e.status === 400);
});

test("userModel.signup: ten dang nhap bat buoc, email lien he tuy chon luu vao alert_email", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: authIs("settings"), status: 200, body: { mailer_autoconfirm: true } },
    { match: authIs("signup"), body: sessionBody() },
  ]);
  await userModel.signup({ username: "User7", password: "secret12" });
  let body = calls.filter((c) => c.path.endsWith("signup")).at(-1).body;
  assert.equal(body.email, "user7@sepcs.vn");
  assert.equal(body.data.username, "user7");
  assert.equal(body.data.full_name, "user7", "Khong nhap ho ten -> dung ten dang nhap");
  assert.equal(body.data.alert_email, undefined, "Khong nhap email -> khong luu email lien he");
  await userModel.signup({ username: "user8", email: "Lien.He@Mail.vn", full_name: "Tran B", password: "secret12" });
  body = calls.filter((c) => c.path.endsWith("signup")).at(-1).body;
  assert.equal(body.email, "user8@sepcs.vn", "Tai khoan van theo ten dang nhap");
  assert.equal(body.data.alert_email, "lien.he@mail.vn");
  assert.equal(body.data.full_name, "Tran B");
});

test("userModel.signup: Supabase tra loi settings that bai -> 503", async (t) => {
  installSupabaseFake(t, [{ match: authIs("settings"), status: 500, body: {} }]);
  await assert.rejects(userModel.signup({ email: "driver01", password: "secret12", full_name: "A" }), (e) => e.status === 503);
});

test("userModel.recover: chan tai khoan ten dang nhap, gui email voi tai khoan that", async (t) => {
  const calls = installSupabaseFake(t, [{ match: authIs("recover"), body: {} }]);
  const { usernameDomain } = await import("../../src/validators/identity.js");
  await assert.rejects(userModel.recover("x@" + usernameDomain), (e) => e.status === 400);
  await userModel.recover("a@b.test");
  assert.equal(calls[0].path, "/auth/v1/recover");
});

test("userModel.restore / changePassword / logout", async (t) => {
  const s = sessionBody();
  let userOk = true;
  installSupabaseFake(t, [
    { match: authIs("verify"), body: s },
    { match: (r) => authIs("user")(r) && r.method === "GET", status: 200, body: () => (userOk ? s.user : null) },
    { match: (r) => authIs("user")(r) && r.method === "PUT", body: s.user },
    { match: authIs("logout"), status: 204, body: null },
  ]);
  const tokens = { access_token: s.access_token, refresh_token: "r" };
  const restored = await userModel.restore(tokens);
  assert.equal(restored.data.user.id, s.user.id);
  const viaOtp = await userModel.restore({ token_hash: "h", type: "recovery" });
  assert.equal(viaOtp.error, null);
  const changed = await userModel.changePassword(tokens, "newpass12", s.user.id);
  assert.equal(changed.error, null);
  const wrongUser = await userModel.changePassword(tokens, "newpass12", "other");
  assert.match(wrongUser.error.message, /Invalid session/);
  const out = await userModel.logout(tokens, s.user.id);
  assert.equal(out.error, null);
  assert.match((await userModel.logout(tokens, "other")).error.message, /Invalid session/);
});

test("cameraService: GET/POST, token thiet bi, loi mang va loi HTTP", async (t) => {
  const saved = { fetch: globalThis.fetch, hub: config.pythonHub, tok: config.deviceToken };
  t.after(() => ((globalThis.fetch = saved.fetch), (config.pythonHub = saved.hub), (config.deviceToken = saved.tok)));
  config.pythonHub = "http://hub.test";
  config.deviceToken = "dev-token";
  const seen = [];
  let mode = "ok";
  globalThis.fetch = async (url, init) => {
    seen.push({ url, init });
    if (mode === "down") throw new Error("ECONNREFUSED");
    return new Response(JSON.stringify({ ok: true }), { status: mode === "bad" ? 500 : 200 });
  };
  assert.deepEqual(await cameraRequest("/api/x"), { ok: true });
  assert.equal(seen[0].init.method, "GET");
  assert.equal(seen[0].init.headers.Authorization, "Bearer dev-token");
  await cameraRequest("/api/y", { a: 1 });
  assert.equal(seen[1].init.method, "POST");
  assert.equal(seen[1].init.body, '{"a":1}');
  mode = "bad";
  await assert.rejects(cameraRequest("/api/x"), (e) => e.status === 502);
  mode = "down";
  await assert.rejects(cameraRequest("/api/x"), (e) => e.status === 503);
  config.deviceToken = "";
  mode = "ok";
  await cameraRequest("/api/x");
  assert.equal(seen.at(-1).init.headers.Authorization, undefined);
});

test("authOrigin: cho phep origin cau hinh va LAN rieng cung host, chan cross-site", () => {
  const run = (headers) => {
    const res = fakeRes();
    let passed = false;
    authOrigin({ headers }, res, () => (passed = true));
    return passed ? "next" : res.statusCode;
  };
  const own = new URL(config.origin).origin;
  assert.equal(run({ origin: own }), "next");
  assert.equal(run({}), "next");
  assert.equal(run({ "sec-fetch-site": "cross-site" }), 403);
  assert.equal(run({ origin: "https://evil.example" }), 403);
  assert.equal(run({ origin: "not a url" }), 403);
  for (const host of ["192.168.1.224:3001", "10.0.0.5:3001", "172.20.1.2:3001", "localhost:3001", "127.0.0.1:3001"])
    assert.equal(run({ origin: "http://" + host, host }), "next", host);
  assert.equal(run({ origin: "http://172.40.1.2:3001", host: "172.40.1.2:3001" }), 403);
  assert.equal(run({ origin: "http://8.8.8.8:3001", host: "8.8.8.8:3001" }), 403);
  assert.equal(run({ origin: "http://192.168.1.224:3001", host: "192.168.1.225:3001" }), 403);
  assert.equal(run({ origin: "ftp://192.168.1.224:3001", host: "192.168.1.224:3001" }), 403);
});
