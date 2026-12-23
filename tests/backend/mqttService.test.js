// mqttService voi client MQTT gia: dang ky topic, nhan status/lwt/ack/anh, gui lenh, het thoi gian ACK.
import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { createMqttService } from "../../src/services/mqttService.js";
import { telemetry } from "./fixtures.js";

function fakeClient({ publishError = null, hang = false } = {}) {
  const c = new EventEmitter();
  c.connected = true;
  c.subscribed = [];
  c.published = [];
  c.subscribe = (topics) => c.subscribed.push(...topics);
  c.publish = (topic, body, opts, cb) => {
    c.published.push({ topic, body: JSON.parse(body), opts });
    if (!hang) cb(publishError);
  };
  c.endAsync = async () => "closed";
  return c;
}
const BOOT = "a".repeat(32);
const settings = { mqttEnabled: true, mqttHost: "broker.test", mqttPort: 8883, mqttUser: "u", mqttPass: "p" };
const msg = (client, topic, obj, retain = false) =>
  client.emit("message", topic, Buffer.from(typeof obj === "string" ? obj : JSON.stringify(obj)), { retain });

test("khong ket noi khi MQTT tat", () => {
  let called = false;
  const s = createMqttService({ connect: () => (called = true), settings: { mqttEnabled: false } });
  s.start(() => {});
  assert.equal(called, false);
  assert.equal(s.connected(), false);
  assert.equal(s.stop(), undefined);
});

test("ket noi, dang ky 4 topic, nhan status / lwt / ack / anh canh bao", async () => {
  const client = fakeClient();
  let url;
  const s = createMqttService({ connect: (u) => ((url = u), client), settings });
  const notified = [];
  const acks = [];
  const observed = [];
  s.attachReconciliation({ ack: (a, retained) => acks.push([a, retained]), observe: (snap) => observed.push(snap) });
  s.start((snap) => notified.push(snap));
  assert.equal(url, "mqtts://broker.test:8883");
  client.emit("connect");
  assert.equal(client.subscribed.length, 4);
  assert.ok(client.subscribed.every((t) => t.startsWith(client.subscribed[0].split("/").slice(0, 3).join("/"))));
  const prefix = client.subscribed[0].replace(/\/status$/, "");
  msg(client, prefix + "/status", telemetry());
  assert.equal(notified.length, 1);
  assert.equal(observed.length, 1);
  assert.equal(s.state.snapshot().online, true);
  msg(client, prefix + "/status", "{not json");
  msg(client, prefix + "/status", { bad: true });
  assert.equal(notified.length, 1);
  msg(client, prefix + "/lwt", "offline");
  assert.equal(notified.length, 2);
  msg(client, prefix + "/ack", { commandId: "c1", status: "PROCESSED" }, true);
  msg(client, prefix + "/ack", "{bad");
  assert.deepEqual(acks, [[{ commandId: "c1", status: "PROCESSED" }, true]]);
  msg(client, prefix + "/alert_photo", "{bad");
  client.emit("message", prefix + "/status", Buffer.alloc(2 * 1024 * 1024 + 1), {});
  client.emit("error", new Error("x"));
  assert.equal(s.connected(), true);
  assert.equal(await s.stop(), "closed");
});

test("publish: tu choi khi offline, gui lenh kem commandSeq, loi gui va het thoi gian", async (t) => {
  const client = fakeClient();
  const s = createMqttService({ connect: () => client, settings });
  await assert.rejects(s.publish({ gate: "OPEN" }), (e) => e.status === 503);
  s.start(() => {});
  client.emit("connect");
  const prefix = client.subscribed[0].replace(/\/status$/, "");
  msg(client, prefix + "/status", { ...telemetry(), protocolVersion: 3, deviceBootId: BOOT, deviceSeq: 1, lastCommandSeq: 5 });
  const out = await s.publish({ gate: "OPEN" });
  assert.equal(out.status, "PUBLISHED");
  const sent = client.published[0].body;
  assert.equal(sent.gate, "OPEN");
  assert.equal(sent.targetBootId, BOOT);
  assert.ok(sent.commandSeq > 5);
  assert.equal(client.published[0].opts.qos, 1);
  await assert.rejects(s.publish({ gate: "OPEN", targetBootId: "boot-old" }), (e) => e.status === 409);
  assert.throws(() => s.prepare({ gate: "OPEN" }, "id", "other-boot"), (e) => e.status === 409);
  const ready = s.prepare({ gate: "CLOSED" }, "id");
  await s.publish(ready, "fixed-id");
  assert.equal(client.published.at(-1).body.commandId, "fixed-id");
  client.publish = (topic, body, opts, cb) => cb(new Error("broker down"));
  await assert.rejects(s.publish({ gate: "OPEN" }), /broker down/);
  await s.requestAck({ id: "c", target_boot_id: "boot-1", sent_command_seq: "9" }).catch(() => {});
  t.mock.timers.enable({ apis: ["setTimeout"] });
  client.publish = () => {};
  const pending = s.publish({ gate: "OPEN" });
  t.mock.timers.tick(5000);
  await assert.rejects(pending, (e) => e.status === 504);
  const ack = s.requestAck({ id: "c", target_boot_id: "boot-1", sent_command_seq: "9" });
  t.mock.timers.tick(5000);
  await assert.rejects(ack, /ACK_QUERY_TIMEOUT/);
});

test("requestAck: gui yeu cau ACK; bo qua khi chua ket noi", async () => {
  const client = fakeClient();
  const s = createMqttService({ connect: () => client, settings });
  assert.equal(await s.requestAck({ id: "c" }), undefined);
  s.start(() => {});
  client.emit("connect");
  const prefix = client.subscribed[0].replace(/\/status$/, "");
  msg(client, prefix + "/status", telemetry());
  await s.requestAck({ id: "c9", target_boot_id: "b", sent_command_seq: "12" });
  assert.deepEqual(client.published[0].body, { ackRequest: "c9", targetBootId: "b", commandSeq: 12 });
});

test("prepare: khong co deviceBootId thi giu nguyen lenh", () => {
  const s = createMqttService({ connect: () => fakeClient(), settings: { mqttEnabled: false } });
  assert.deepEqual(s.prepare({ gate: "OPEN" }, "id"), { gate: "OPEN" });
});

test("broker noi bo Mosquitto: MQTT_TLS=false -> ket noi mqtt:// khong TLS", () => {
  const client = fakeClient();
  let url;
  const s = createMqttService({ connect: (u) => ((url = u), client), settings: { ...settings, mqttHost: "127.0.0.1", mqttPort: 1883, mqttTls: false } });
  s.start(() => {});
  assert.equal(url, "mqtt://127.0.0.1:1883");
  s.stop();
});

test("mqttUseTls: co cờ thì theo cờ, không cờ thì suy theo cổng", async () => {
  const { mqttUseTls } = await import("../../src/config/env.js");
  assert.equal(mqttUseTls("false", 8883), false);
  assert.equal(mqttUseTls("0", 8883), false);
  assert.equal(mqttUseTls("true", 1883), true);
  assert.equal(mqttUseTls(undefined, 1883), false);
  assert.equal(mqttUseTls("", 8883), true);
});
