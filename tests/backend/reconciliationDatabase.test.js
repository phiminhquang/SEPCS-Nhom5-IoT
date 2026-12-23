import test from "node:test";
import assert from "node:assert/strict";
import { PGlite } from "@electric-sql/pglite";
import { randomUUID } from "node:crypto";
import { buildDatabaseBundle } from "../../scripts/database-bundle.js";
const uid = "11111111-1111-4111-8111-111111111111",
  boot = "a".repeat(32),
  nextBoot = "b".repeat(32);
test("trusted reconciliation persists ACKs and closes only verified departed sessions", async (t) => {
  const db = new PGlite();
  try {
    await db.exec(
      `CREATE SCHEMA auth;CREATE TABLE auth.users(id uuid PRIMARY KEY,email text,raw_user_meta_data jsonb DEFAULT '{}'::jsonb);CREATE ROLE anon;CREATE ROLE authenticated;CREATE ROLE service_role;CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;GRANT USAGE ON SCHEMA auth,public TO authenticated,service_role;INSERT INTO auth.users(id,email)VALUES('${uid}','driver@example.test');`,
    );
    await db.exec(await buildDatabaseBundle());
    async function rpc(sql, args) {
      await db.exec("SET ROLE service_role");
      try {
        return (await db.query(sql, args)).rows[0]?.value;
      } finally {
        await db.exec("RESET ROLE");
      }
    }
    async function seed(slot) {
      const id = randomUUID();
      await db.query(
        "INSERT INTO public.sepcs_parking_sessions(id,user_id,slot_id)VALUES($1,$2,$3)",
        [id, uid, slot],
      );
      await db.query(
        "UPDATE public.sepcs_parking_slots SET active_session=$1 WHERE id=$2",
        [id, slot],
      );
      return id;
    }
    async function cmd(session, sequence) {
      const id = randomUUID();
      await db.query(
        'INSERT INTO public.sepcs_device_commands(id,user_id,session_id,payload,dispatch_state,target_boot_id,sent_command_seq)VALUES($1,$2,$3,\'{"slotId":"A01","pillarState":"CHARGING"}\',\'SENDING\',$4,$5)',
        [id, uid, session, boot, sequence],
      );
      return id;
    }
    function sample(
      seq,
      {
        slot = "A01",
        empty = false,
        energy = 10,
        deviceBootId = boot,
        healthy = true,
      } = {},
    ) {
      return {
        protocolVersion: 3,
        deviceBootId,
        deviceSeq: seq,
        camOccluded: false,
        slots: ["A01", "A02", "A03", "A04"].map((id) => ({
          id,
          status: id === slot && !empty ? "CHARGING" : "EMPTY",
          occupied: id === slot && !empty,
          chargePower: id === slot && !empty ? 100 : 0,
          ultraOk: healthy,
          tempOk: true,
          tempC: 35,
          ...(id === slot ? { energy_kwh_total: energy } : {}),
        })),
      };
    }
    async function observe(value) {
      return rpc("SELECT public.sepcs_reconcile_device($1) AS value", [value]);
    }
    async function age(id) {
      await db.query(
        "UPDATE public.sepcs_parking_sessions SET observed_at=clock_timestamp()-interval '3 seconds',empty_since=CASE WHEN empty_since IS NOT NULL THEN clock_timestamp()-interval '7 seconds' END WHERE id=$1",
        [id],
      );
    }
    async function row(id) {
      return (
        await db.query(
          "SELECT * FROM public.sepcs_parking_sessions WHERE id=$1",
          [id],
        )
      ).rows[0];
    }
    await t.test("only an admin may queue global controls", async () => {
      await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)", [
        uid,
      ]);
      await db.exec("SET ROLE authenticated");
      await assert.rejects(
        db.query("SELECT public.sepcs_queue_control($1,$2)", [
          randomUUID(),
          { action: "arm" },
        ]),
        /FORBIDDEN/,
      );
      await db.exec("RESET ROLE");
      await db.query(
        "UPDATE public.user_profiles SET role='admin' WHERE id=$1",
        [uid],
      );
      await db.exec("SET ROLE authenticated");
      for (const payload of [
        { admin: true },
        { gate: "OPEN", action: "arm" },
        { fanLevel: 37 },
      ])
        await assert.rejects(
          db.query("SELECT public.sepcs_queue_control($1,$2)", [
            randomUUID(),
            payload,
          ]),
          /INVALID_REQUEST/,
        );
      const id = randomUUID();
      await db.query("SELECT public.sepcs_queue_control($1,$2)", [
        id,
        { gate: "OPEN" },
      ]);
      const r = await db.query("SELECT public.sepcs_claim_command($1) AS row", [
        id,
      ]);
      assert.equal(r.rows[0].row.dispatch_state, "SENDING");
      assert.equal(r.rows[0].row.session_id, null);
      await db.exec("RESET ROLE");
    });
    const session = await seed("A01"),
      command = await cmd(session, 1);
    await t.test(
      "anonymous and ordinary accounts cannot write trusted observations",
      async () => {
        await db.exec("SET ROLE authenticated");
        await assert.rejects(
          db.query("SELECT public.sepcs_reconcile_device($1)", [sample(1)]),
          /permission denied/,
        );
        await assert.rejects(
          db.query("SELECT public.sepcs_record_device_ack($1,$2,$3,$4)", [
            command,
            boot,
            "PROCESSED",
            1,
          ]),
          /permission denied/,
        );
        await db.exec("RESET ROLE");
      },
    );
    await t.test(
      "ACK validates both boot and sequence and is immutable on duplicates",
      async () => {
        assert.equal(
          await rpc(
            "SELECT public.sepcs_record_device_ack($1,$2,$3,$4) AS value",
            [command, nextBoot, "PROCESSED", 1],
          ),
          false,
        );
        assert.equal(
          await rpc(
            "SELECT public.sepcs_record_device_ack($1,$2,$3,$4) AS value",
            [command, boot, "PROCESSED", 2],
          ),
          false,
        );
        assert.equal(
          await rpc(
            "SELECT public.sepcs_record_device_ack($1,$2,$3,$4) AS value",
            [command, boot, "PROCESSED", 1],
          ),
          true,
        );
        assert.equal(
          await rpc(
            "SELECT public.sepcs_record_device_ack($1,$2,$3,$4) AS value",
            [command, boot, "STALE_COMMAND", 1],
          ),
          false,
        );
      },
    );
    await t.test(
      "real counter deltas and observed charging time survive duplicate samples",
      async () => {
        await observe(sample(1));
        await age(session);
        await observe(sample(2, { energy: 10.2 }));
        const before = await row(session);
        assert.ok(Number(before.charging_seconds) >= 3);
        assert.equal(Number(before.energy_kwh), 0.2);
        assert.equal(Number(before.max_temp_c), 35);
        await observe(sample(2, { energy: 99 }));
        assert.equal(Number((await row(session)).energy_kwh), 0.2);
      },
    );
    await t.test(
      "three fresh empty samples close a departed session once",
      async () => {
        await age(session);
        assert.equal(
          await observe(sample(3, { empty: true, energy: 10.3 })),
          0,
        );
        await age(session);
        assert.equal(
          await observe(sample(4, { empty: true, energy: 10.3 })),
          0,
        );
        await age(session);
        assert.equal(
          await observe(sample(5, { empty: true, energy: 10.3 })),
          1,
        );
        const closed = await row(session);
        assert.equal(closed.end_reason, "VEHICLE_DEPARTED");
        assert.equal(Number(closed.energy_kwh), 0.3);
        assert.equal(
          (
            await db.query(
              "SELECT active_session FROM public.sepcs_parking_slots WHERE id='A01'",
            )
          ).rows[0].active_session,
          null,
        );
        await observe(sample(5, { empty: true }));
        assert.equal(
          (await row(session)).ended_at.getTime(),
          closed.ended_at.getTime(),
        );
      },
    );
    const pending = await seed("A02"),
      pendingCommand = await cmd(pending, 2);
    await t.test(
      "a pending ACK prevents automatic release until it is resolved",
      async () => {
        await observe(sample(6, { slot: "A02" }));
        for (const seq of [7, 8, 9]) {
          await age(pending);
          await observe(sample(seq, { slot: "A02", empty: true }));
        }
        assert.equal((await row(pending)).ended_at, null);
        await rpc(
          "SELECT public.sepcs_record_device_ack($1,$2,$3,$4) AS value",
          [pendingCommand, boot, "PROCESSED", 2],
        );
        await age(pending);
        assert.equal(
          await observe(sample(10, { slot: "A02", empty: true })),
          1,
        );
      },
    );
    const restarted = await seed("A03");
    await cmd(restarted, 3);
    await t.test(
      "a reboot invalidates energy continuity and never replays retired boot samples",
      async () => {
        await observe(sample(11, { slot: "A03", energy: 20 }));
        await observe(
          sample(1, {
            slot: "A03",
            deviceBootId: nextBoot,
            empty: true,
            healthy: false,
          }),
        );
        assert.equal((await row(restarted)).ended_at, null);
        assert.equal(
          await observe(sample(99, { slot: "A03", energy: 999 })),
          0,
        );
        for (const seq of [2, 3, 4]) {
          await age(restarted);
          await observe(
            sample(seq, {
              slot: "A03",
              deviceBootId: nextBoot,
              empty: true,
              energy: 0,
            }),
          );
        }
        const result = await row(restarted);
        assert.ok(result.ended_at);
        assert.equal(result.energy_kwh, null);
        assert.equal(result.measurement_complete, false);
      },
    );
    const reset = await seed("A04");
    await observe(
      sample(5, { slot: "A04", deviceBootId: nextBoot, energy: 10 }),
    );
    await age(reset);
    await observe(
      sample(6, { slot: "A04", deviceBootId: nextBoot, energy: 9 }),
    );
    assert.equal((await row(reset)).energy_kwh, null);
  } finally {
    await db.close();
  }
});
