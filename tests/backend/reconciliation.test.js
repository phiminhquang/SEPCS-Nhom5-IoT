import test from "node:test";
import assert from "node:assert/strict";
import { createReconciliationService } from "../../src/services/reconciliationService.js";
import { createDeviceState } from "../../src/models/deviceState.js";
import { telemetry } from "./fixtures.js";
const boot = "a".repeat(32),
  id = "11111111-1111-4111-8111-111111111111";
const payload = () => ({
  ...telemetry(),
  protocolVersion: 3,
  deviceBootId: boot,
  deviceSeq: 1,
});
test("reconciliation ignores retained, stale and malformed device input", async () => {
  let observations = 0,
    acks = 0;
  const service = createReconciliationService({
    enabled: true,
    model: { observe: async () => observations++, ack: async () => acks++ },
  });
  assert.equal(service.observe({ online: false, payload: payload() }), false);
  assert.equal(
    service.observe({ online: true, retained: true, payload: payload() }),
    false,
  );
  assert.equal(
    service.observe({ online: true, payload: { ...payload(), slots: [] } }),
    false,
  );
  assert.equal(
    service.ack(
      {
        protocolVersion: 3,
        commandId: id,
        deviceBootId: boot,
        commandSeq: 1,
        status: "PROCESSED",
      },
      true,
    ),
    false,
  );
  assert.equal(
    service.ack({
      protocolVersion: 3,
      commandId: id,
      deviceBootId: boot,
      commandSeq: 1,
      status: "PROCESSED",
    }),
    true,
  );
  assert.equal(service.observe({ online: true, payload: payload() }), true);
  await service.idle();
  assert.equal(observations, 1);
  assert.equal(acks, 1);
  service.stop();
});
test("disabled reconciliation never uses a privileged database", async () => {
  const service = createReconciliationService({
    enabled: false,
    model: {
      observe: () => {
        throw Error("must not call");
      },
    },
  });
  assert.equal(service.observe({ online: true, payload: payload() }), false);
  service.stop();
});
test("device state rejects out-of-order packets and retired boots", () => {
  const state = createDeviceState();
  assert.equal(state.ingest(payload()), true);
  assert.equal(state.ingest({ ...payload(), deviceSeq: 1 }), false);
  assert.equal(state.ingest({ ...payload(), deviceSeq: 2 }), true);
  assert.equal(
    state.ingest({ ...payload(), deviceBootId: "b".repeat(32) }),
    true,
  );
  assert.equal(state.ingest({ ...payload(), deviceSeq: 99 }), false);
});
test("background reconciliation queries missing acknowledgements without replaying commands", async () => {
  const queried = [];
  const command = { id, target_boot_id: boot, sent_command_seq: 123 };
  const service = createReconciliationService({
    enabled: true,
    model: {
      observe: async () => {},
      ack: async () => {},
      pending: async () => [command],
    },
    requestAck: async (c) => queried.push(c),
  });
  service.observe({ online: true, payload: payload() });
  await service.idle();
  assert.deepEqual(queried, [command]);
  service.stop();
});

test("command envelopes bind the current boot and monotonically increase after Node restarts", async () => {
  const { createMqttService } =
    await import("../../src/services/mqttService.js");
  const mqtt = createMqttService();
  mqtt.state.ingest({ ...payload(), lastCommandSeq: Date.now() * 1000 + 100 });
  const first = mqtt.prepare(
      { slotId: "A01", pillarState: "CHARGING" },
      id,
      boot,
    ),
    second = mqtt.prepare({ slotId: "A01", pillarState: "STOP" }, id, boot);
  assert.equal(first.targetBootId, boot);
  assert.ok(second.commandSeq > first.commandSeq);
  assert.ok(Number.isSafeInteger(second.commandSeq));
  mqtt.state.ingest({ ...payload(), deviceBootId: "b".repeat(32) });
  assert.throws(() => mqtt.prepare({}, id, boot), /khởi động lại/);
});

test("database failures back off and coalesce telemetry instead of retrying each packet", async () => {
  let attempts = 0;
  const seen = [];
  const service = createReconciliationService({
    enabled: true,
    retryMs: 20,
    log: () => {},
    model: {
      observe: async (data) => {
        attempts++;
        if (attempts === 1) throw Error("offline");
        seen.push(data.deviceSeq);
      },
      ack: async () => {},
    },
  });
  service.observe({ online: true, payload: payload() });
  await service.idle();
  for (let seq = 2; seq <= 10; seq++)
    service.observe({
      online: true,
      payload: { ...payload(), deviceSeq: seq },
    });
  assert.equal(attempts, 1);
  await new Promise((r) => setTimeout(r, 35));
  await service.idle();
  assert.deepEqual(seen, [10]);
  service.stop();
});
