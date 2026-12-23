import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import express from "express";
import request from "supertest";
import { PGlite } from "@electric-sql/pglite";
import { parkingRoutes } from "../../src/routes/parking.js";
import {
  assertDeviceAction,
  createParkingService,
} from "../../src/services/parkingService.js";
import { actions, guestActions } from "../../src/validators/parking.js";
import {
  estimateSessionEnergyKwh,
  hasMeasuredEnergy,
} from "../../src/views/services/sessionMetrics.js";
import { parkedTelemetry, telemetry } from "./fixtures.js";

function createHarness() {
  let online = true;
  let publishMode = "ok";
  let summaryImpl = async () => [
    { id: "A01", reserved: false, hasSession: false },
    { id: "A02", reserved: false, hasSession: true },
    { id: "A03", reserved: true, hasSession: false },
    { id: "A04", reserved: false, hasSession: false },
  ];
  const published = [];
  const snapshot = { online: true, payload: parkedTelemetry() };
  const mqtt = {
    state: { snapshot: () => snapshot },
    connected: () => online,
    publish: async (payload, id) => {
      await new Promise((r) => setTimeout(r, 5));
      if (publishMode === "boot409")
        throw Object.assign(new Error("boot changed"), { status: 409 });
      if (publishMode === "offline503")
        throw Object.assign(new Error("offline"), { status: 503 });
      published.push({ payload, id });
      if (publishMode === "timeout")
        throw Object.assign(new Error("timeout"), { status: 504 });
      return { commandId: id, status: "PUBLISHED" };
    },
  };
  const makeModel = () => ({
    publicSummary: () => summaryImpl(),
  });
  const app = express();
  app.use(express.json());
  app.use("/api/parking", parkingRoutes(mqtt, makeModel));
  app.use((err, req, res, next) =>
    res.status(err.status || 500).json({ error: err.message }),
  );
  return {
    app,
    service: createParkingService(mqtt, makeModel),
    snapshot,
    published,
    setOnline: (v) => {
      online = v;
      snapshot.online = v;
    },
    setPublishMode: (m) => {
      publishMode = m;
    },
    setSummary: (fn) => {
      summaryImpl = fn;
    },
  };
}

test("reservation actions are removed from HTTP validators and device guard", () => {
  assert.deepEqual(actions, ["start-session", "stop-charge", "finish-session"]);
  assert.deepEqual(guestActions, ["start-session", "stop-charge"]);
  for (const disabled of ["reserve", "cancel-reservation"]) {
    assert.throws(
      () =>
        assertDeviceAction(disabled, "A01", {
          online: true,
          payload: telemetry(),
        }),
      (e) => e.status === 400,
    );
  }
});

test("guest parking HTTP endpoints support public summary, start, and stop", async () => {
  const h = createHarness();
  const sum = await request(h.app).get("/api/parking/public-summary");
  assert.equal(sum.status, 200);
  assert.equal(sum.body.slots.length, 4);
  assert.equal(sum.body.device.online, true);

  const start = await request(h.app)
    .post("/api/parking/guest/start-session")
    .send({ slotId: "A01", requestId: randomUUID() });
  assert.equal(start.status, 202);
  assert.equal(start.body.guest, true);
  assert.equal(start.body.status, "PUBLISHED");
  assert.deepEqual(h.published[0].payload, {
    slotId: "A01",
    pillarState: "CHARGING",
  });

  h.snapshot.payload.latched = true;
  h.snapshot.payload.priorityLevel = "P0";
  const stop = await request(h.app)
    .post("/api/parking/guest/stop-charge")
    .send({ slotId: "A01", requestId: randomUUID() });
  assert.equal(stop.status, 202);
  assert.deepEqual(h.published[1].payload, {
    slotId: "A01",
    pillarState: "STOP",
  });
});

test("guest parking blocks claimed slots and fails closed on DB error", async () => {
  const h = createHarness();
  h.snapshot.payload.slots[1] = { ...h.snapshot.payload.slots[0], id: "A02" };
  h.snapshot.payload.slots[2] = { ...h.snapshot.payload.slots[0], id: "A03" };

  const active = await request(h.app)
    .post("/api/parking/guest/start-session")
    .send({ slotId: "A02", requestId: randomUUID() });
  assert.equal(active.status, 409);

  const reserved = await request(h.app)
    .post("/api/parking/guest/start-session")
    .send({ slotId: "A03", requestId: randomUUID() });
  assert.equal(reserved.status, 409);

  h.setSummary(async () => {
    throw Object.assign(new Error("db down"), { status: 502 });
  });
  const dbErr = await request(h.app)
    .post("/api/parking/guest/start-session")
    .send({ slotId: "A01", requestId: randomUUID() });
  assert.equal(dbErr.status, 503);

  h.setSummary(async () => []);
  const missing = await request(h.app)
    .post("/api/parking/guest/start-session")
    .send({ slotId: "A01", requestId: randomUUID() });
  assert.equal(missing.status, 503);
  assert.equal(h.published.length, 0);
});

test("guest parking deduplicates retries, rejects conflicts, and preserves UNKNOWN", async () => {
  const h = createHarness();
  const id = randomUUID();
  const [first, second] = await Promise.all([
    h.service.executeGuest("start-session", { slotId: "A01", requestId: id }),
    h.service.executeGuest("start-session", { slotId: "A01", requestId: id }),
  ]);
  assert.equal(h.published.length, 1);
  assert.equal(first.status, "PUBLISHED");
  assert.equal(second.replayed, true);

  await assert.rejects(
    h.service.executeGuest("stop-charge", { slotId: "A01", requestId: id }),
    (e) => e.status === 409,
  );
  await assert.rejects(
    h.service.executeGuest("start-session", { slotId: "A04", requestId: id }),
    (e) => e.status === 409,
  );

  h.setPublishMode("timeout");
  const ambId = randomUUID();
  const amb = await h.service.executeGuest("start-session", {
    slotId: "A01",
    requestId: ambId,
  });
  assert.equal(amb.status, "UNKNOWN");
  const ambRetry = await h.service.executeGuest("start-session", {
    slotId: "A01",
    requestId: ambId,
  });
  assert.equal(ambRetry.status, "UNKNOWN");
  assert.equal(ambRetry.replayed, true);
  assert.equal(h.published.length, 2);

  h.setPublishMode("boot409");
  const bootId = randomUUID();
  await assert.rejects(
    h.service.executeGuest("start-session", {
      slotId: "A01",
      requestId: bootId,
    }),
    (e) => e.status === 409,
  );
  h.setPublishMode("ok");
  const afterBoot = await h.service.executeGuest("start-session", {
    slotId: "A01",
    requestId: bootId,
  });
  assert.equal(afterBoot.status, "PUBLISHED");
});

test("migration 009 exposes only anonymous boolean slot status", async () => {
  const alice = "11111111-1111-4111-8111-111111111111";
  const bob = "22222222-2222-4222-8222-222222222222";
  const db = new PGlite();
  try {
    await db.exec(`CREATE SCHEMA auth; CREATE TABLE auth.users(id uuid PRIMARY KEY);
      CREATE ROLE anon; CREATE ROLE authenticated;
      CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
      GRANT USAGE ON SCHEMA public,auth TO authenticated;
      INSERT INTO auth.users VALUES ('${alice}'),('${bob}');`);
    const m001 = await readFile(
      new URL("../../database/migrations/001_parking.sql", import.meta.url),
      "utf8",
    );
    const m009 = await readFile(
      new URL(
        "../../database/migrations/009_guest_slot_status.sql",
        import.meta.url,
      ),
      "utf8",
    );
    await db.exec(m001);
    await db.exec(m009);
    await db.exec(m009);

    await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)", [
      alice,
    ]);
    await db.exec("SET ROLE authenticated");
    const started = (
      await db.query(
        "SELECT public.sepcs_parking_action('start-session','A01',$1,80) AS v",
        [randomUUID()],
      )
    ).rows[0].v;
    await db.exec("RESET ROLE");
    await db.query(
      "UPDATE public.sepcs_parking_slots SET reservation_user=$1,reserved_until=now()+interval '5 minutes' WHERE id='A02'",
      [bob],
    );

    await db.exec("SET ROLE anon");
    const raw = (
      await db.query("SELECT public.sepcs_public_slot_status() AS v")
    ).rows[0].v;
    const text = JSON.stringify(raw);
    assert.equal(text.includes(alice), false);
    assert.equal(text.includes(bob), false);
    assert.equal(text.includes(started.sessionId), false);
    assert.deepEqual(
      raw.map((s) => Object.keys(s).sort()),
      [
        ["hasSession", "id", "reserved"],
        ["hasSession", "id", "reserved"],
        ["hasSession", "id", "reserved"],
        ["hasSession", "id", "reserved"],
      ],
    );
    assert.deepEqual(raw, [
      { id: "A01", reserved: false, hasSession: true },
      { id: "A02", reserved: true, hasSession: false },
      { id: "A03", reserved: false, hasSession: false },
      { id: "A04", reserved: false, hasSession: false },
    ]);
    await assert.rejects(
      db.query("SELECT * FROM public.sepcs_parking_slots"),
      /permission denied/,
    );
    await db.exec("RESET ROLE");

    await db.exec(
      "UPDATE public.sepcs_parking_slots SET reserved_until=now()-interval '1 second' WHERE id='A02'",
    );
    await db.exec("SET ROLE authenticated");
    const afterExpiry = (
      await db.query("SELECT public.sepcs_public_slot_status() AS v")
    ).rows[0].v;
    assert.equal(afterExpiry[1].reserved, false);
    await db.exec("RESET ROLE");
  } finally {
    await db.close();
  }
});

test("sessionMetrics estimates kWh only when charging or closed", () => {
  assert.equal(hasMeasuredEnergy({ energy_kwh: 0, energy_valid: true }), true);
  assert.equal(
    hasMeasuredEnergy({ energy_kwh: 0.25, energy_valid: false }),
    false,
  );
  assert.equal(hasMeasuredEnergy({ energy_kwh: null }), false);
  assert.equal(
    estimateSessionEnergyKwh({
      charging_seconds: 1800,
      requested_at: "2026-12-17T00:00:00Z",
      ended_at: "2026-12-17T02:00:00Z",
    }),
    3.6,
  );
  assert.equal(
    estimateSessionEnergyKwh({
      charging_seconds: 0,
      requested_at: "2026-12-17T00:00:00Z",
      ended_at: "2026-12-17T00:30:00Z",
    }),
    3.6,
  );
  assert.equal(
    estimateSessionEnergyKwh({
      charging_seconds: 0,
      requested_at: "2026-12-17T00:00:00Z",
      ended_at: null,
    }),
    null,
  );
  assert.equal(
    estimateSessionEnergyKwh({
      charging_seconds: 0,
      requested_at: "2026-12-17T01:00:00Z",
      ended_at: "2026-12-17T00:30:00Z",
    }),
    null,
  );
});
