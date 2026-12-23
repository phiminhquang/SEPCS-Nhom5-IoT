// Model goi Supabase: kiem tra tham so gui di va cach doi loi Supabase -> HTTP status + thong bao tieng Viet.
import test from "node:test";
import assert from "node:assert/strict";
import { installSupabaseFake, rpcIs, tableIs, pgError } from "./supabaseFake.js";
import { alertModel } from "../../src/models/alertModel.js";
import { commandModel } from "../../src/models/commandModel.js";
import { history, escapeRegex } from "../../src/models/historyModel.js";
import { adminUserModel } from "../../src/models/adminUserModel.js";
import { jwtSessionModel } from "../../src/models/jwtSessionModel.js";
import { parkingModel } from "../../src/models/parkingModel.js";
import { reconciliationModel } from "../../src/models/reconciliationModel.js";
import { database } from "../../src/config/database.js";
import { config } from "../../src/config/env.js";

async function rejectsWith(promise, status, text) {
  await assert.rejects(promise, (e) => {
    assert.equal(e.status, status);
    if (text) assert.match(e.message, text);
    return true;
  });
}

test("database() bao 503 khi chua cau hinh Supabase", () => {
  const saved = { url: config.url, key: config.key };
  config.url = "";
  config.key = "";
  try {
    assert.throws(() => database(), (e) => e.status === 503);
  } finally {
    Object.assign(config, saved);
  }
});

test("database(token) gui kem Authorization", async (t) => {
  const calls = installSupabaseFake(t);
  await database("user-token").rpc("ping");
  assert.equal(calls[0].headers.get("authorization"), "Bearer user-token");
});

test("alertModel: list/read va doi loi", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: rpcIs("sepcs_user_alerts"), body: [{ id: 1 }] },
    { match: rpcIs("sepcs_read_alert"), status: 404, body: pgError("PGRST202") },
  ]);
  assert.deepEqual(await alertModel.list("tk"), [{ id: 1 }]);
  await rejectsWith(alertModel.read("tk", 5), 503, /migration 003/);
  assert.deepEqual(calls[1].body, { p_event: 5 });
});

test("alertModel: loi khac -> 502", async (t) => {
  installSupabaseFake(t, [{ match: rpcIs("sepcs_user_alerts"), status: 500, body: pgError("XX000") }]);
  await rejectsWith(alertModel.list("tk"), 502);
});

test("commandModel: list, review, cac loi 409/503/502", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: rpcIs("sepcs_admin_commands"), body: [{ id: "c1" }] },
    { match: (r) => rpcIs("sepcs_review_command")(r) && r.body.p_note === "a", status: 400, body: pgError("P0001", "COMMAND_CHANGED") },
    { match: (r) => rpcIs("sepcs_review_command")(r) && r.body.p_note === "b", status: 404, body: pgError("42P01") },
    { match: rpcIs("sepcs_review_command"), status: 500, body: pgError("XX000") },
  ]);
  assert.deepEqual(await commandModel.list("tk"), [{ id: "c1" }]);
  await rejectsWith(commandModel.review("tk", { commandId: "c1", expected: "x", note: "a" }), 409, /đã thay đổi/);
  await rejectsWith(commandModel.review("tk", { commandId: "c1", expected: "x", note: "b" }), 503);
  await rejectsWith(commandModel.review("tk", { commandId: "c1", expected: "x", note: "c" }), 502);
  assert.deepEqual(calls[1].body, { p_id: "c1", p_expected: "x", p_note: "a" });
});

test("historyModel: escape regex, tham so mac dinh va loi", async (t) => {
  assert.equal(escapeRegex("a.b*(c)"), "a\\.b\\*\\(c\\)");
  const calls = installSupabaseFake(t, [
    { match: (r) => rpcIs("sepcs_search_history")(r) && r.body.p_kind === "bad", status: 404, body: pgError("PGRST205") },
    { match: (r) => rpcIs("sepcs_search_history")(r) && r.body.p_kind === "err", status: 500, body: pgError("XX000") },
    { match: rpcIs("sepcs_search_history"), body: { data: [], total: 0 } },
  ]);
  assert.deepEqual(await history("charging", "tk"), { data: [], total: 0 });
  assert.deepEqual(calls[0].body, {
    p_kind: "charging", p_pattern: "", p_slot: null, p_from: null, p_to: null, p_limit: 50, p_offset: 0,
  });
  await history("charging", "tk", { q: "A0.", slotId: "A01", from: "2026-12-01", to: "2026-12-20", limit: 5, offset: 10 });
  assert.equal(calls[1].body.p_pattern, "A0\\.");
  assert.equal(calls[1].body.p_slot, "A01");
  await rejectsWith(history("bad", "tk"), 503, /migration 002/);
  await rejectsWith(history("err", "tk"), 502);
});

test("adminUserModel: list/role va loi LAST_ADMIN / migration / khac", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: rpcIs("sepcs_admin_users"), body: [{ id: "u" }] },
    { match: (r) => rpcIs("sepcs_set_user_role")(r) && r.body.p_role === "user", status: 400, body: pgError("P0001", "LAST_ADMIN") },
    { match: (r) => rpcIs("sepcs_set_user_role")(r) && r.body.p_role === "x", status: 404, body: pgError("PGRST202") },
    { match: rpcIs("sepcs_set_user_role"), status: 500, body: pgError("XX000") },
  ]);
  assert.deepEqual(await adminUserModel.list("tk", "a+b"), [{ id: "u" }]);
  assert.equal(calls[0].body.p_pattern, "a\\+b");
  await rejectsWith(adminUserModel.role("tk", { userId: "u", role: "user" }), 409, /quản trị viên/);
  await rejectsWith(adminUserModel.role("tk", { userId: "u", role: "x" }), 503);
  await rejectsWith(adminUserModel.role("tk", { userId: "u", role: "admin" }), 502);
});

test("jwtSessionModel: list/find/create/rotate/revoke va loi", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: tableIs("sepcs_jwt_sessions"), body: [{ id: "s1", user_id: "u" }] },
    { match: rpcIs("sepcs_revoke_jwt_session"), status: 401, body: pgError("PGRST301") },
    { match: rpcIs("sepcs_rotate_jwt_session"), status: 404, body: pgError("42P01") },
    { match: rpcIs("sepcs_create_jwt_session"), body: true },
  ]);
  assert.deepEqual(await jwtSessionModel.list("tk"), [{ id: "s1", user_id: "u" }]);
  assert.match(calls[0].search, /revoked_at=is\.null/);
  assert.deepEqual(await jwtSessionModel.find("tk", "s1"), { id: "s1", user_id: "u" });
  assert.equal(await jwtSessionModel.create("tk", "s1", "h", "2027-01-01"), true);
  await rejectsWith(jwtSessionModel.rotate("tk", "s1", "a", "b"), 503, /migration 006/);
  await rejectsWith(jwtSessionModel.revoke("tk", "s1"), 401, /hết hạn/);
});

test("jwtSessionModel: loi khong xac dinh -> 502", async (t) => {
  installSupabaseFake(t, [{ match: tableIs("sepcs_jwt_sessions"), status: 500, body: pgError("XX000") }]);
  await rejectsWith(jwtSessionModel.list("tk"), 502);
});

test("parkingModel: moi ham goi dung RPC / bang", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: tableIs("sepcs_parking_sessions"), body: [{ id: "p" }] },
    { match: tableIs("sepcs_device_commands"), body: (r) => (r.accept.includes("object") ? { id: "c" } : [{ id: "c" }]) },
    { match: tableIs("sepcs_parking_requests"), body: { id: "r" } },
  ]);
  const m = parkingModel("tk");
  await m.queueControl("id1", { gate: "OPEN" });
  await m.summary();
  await m.publicSummary();
  assert.deepEqual(await m.sessions(), [{ id: "p" }]);
  assert.deepEqual(await m.commands(), [{ id: "c" }]);
  assert.deepEqual(await m.request("r"), { id: "r" });
  assert.deepEqual(await m.command("c"), { id: "c" });
  await m.action("reserve", { slotId: "A01", requestId: "q", targetSoc: 80 });
  await m.bindBoot("c", "boot", 7);
  await m.claim("c");
  await m.finish("c", "PUBLISHED");
  const rpcs = calls.filter((c) => c.path.startsWith("/rest/v1/rpc/")).map((c) => c.path.split("/").pop());
  assert.deepEqual(rpcs, [
    "sepcs_queue_control", "sepcs_parking_summary", "sepcs_public_slot_status", "sepcs_parking_action",
    "sepcs_bind_command_boot", "sepcs_claim_command", "sepcs_finish_command",
  ]);
  const act = calls.find((c) => c.path.endsWith("sepcs_parking_action"));
  assert.deepEqual(act.body, { p_action: "reserve", p_slot: "A01", p_request_id: "q", p_target_soc: 80 });
});

test("parkingModel: doi ma loi nghiep vu va loi database", async (t) => {
  installSupabaseFake(t, [
    { match: (r) => rpcIs("sepcs_parking_action")(r) && r.body.p_slot === "A01", status: 400, body: pgError("P0001", "SLOT_BUSY") },
    { match: (r) => rpcIs("sepcs_parking_action")(r) && r.body.p_slot === "A02", status: 400, body: pgError("P0001", "NOT_OWNER") },
    { match: (r) => rpcIs("sepcs_parking_action")(r) && r.body.p_slot === "A03", status: 404, body: pgError("PGRST202") },
    { match: rpcIs("sepcs_parking_action"), status: 500, body: pgError("XX000") },
  ]);
  const m = parkingModel("tk");
  await rejectsWith(m.action("reserve", { slotId: "A01" }), 409, /tài khoản khác/);
  await rejectsWith(m.action("reserve", { slotId: "A02" }), 403);
  await rejectsWith(m.action("reserve", { slotId: "A03" }), 503, /INSTALL\.sql/);
  await rejectsWith(m.action("reserve", { slotId: "A04" }), 502);
});

test("reconciliationModel: pending/observe/ack dung service key", async (t) => {
  const calls = installSupabaseFake(t, [
    { match: tableIs("sepcs_device_commands"), body: [{ id: "c1" }] },
    { match: rpcIs("sepcs_record_device_ack"), status: 500, body: pgError("XX000") },
  ]);
  assert.deepEqual(await reconciliationModel.pending(), [{ id: "c1" }]);
  assert.equal(calls[0].headers.get("apikey"), "service-key");
  await reconciliationModel.observe({ online: true });
  await assert.rejects(
    reconciliationModel.ack({ commandId: "c1", deviceBootId: "b", status: "PROCESSED", commandSeq: 1 }),
    (e) => e.message === "RECONCILIATION_DATABASE_ERROR" && e.code === "XX000",
  );
});
