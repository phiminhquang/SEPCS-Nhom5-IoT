import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { PGlite } from "@electric-sql/pglite";
const alice = "11111111-1111-4111-8111-111111111111";
const bob = "22222222-2222-4222-8222-222222222222";
test("PostgreSQL migration and RLS", async (t) => {
  const db = new PGlite();
  try {
    await db.exec(`CREATE SCHEMA auth; CREATE TABLE auth.users(id uuid PRIMARY KEY);
   CREATE ROLE anon; CREATE ROLE authenticated;
   CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
   GRANT USAGE ON SCHEMA public,auth TO authenticated;
   INSERT INTO auth.users VALUES ('${alice}'),('${bob}');`);
    const sql = await readFile(
      new URL("../../database/migrations/001_parking.sql", import.meta.url),
      "utf8",
    );
    await db.exec(sql);
    await db.exec(sql);
    async function as(user, work) {
      await db.exec("RESET ROLE");
      await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)", [
        user,
      ]);
      await db.exec("SET ROLE authenticated");
      try {
        return await work();
      } finally {
        await db.exec("RESET ROLE");
      }
    }
    const action = (user, kind, slot = "A01", id = randomUUID()) =>
      as(user, async () => {
        const { rows } = await db.query(
          "SELECT public.sepcs_parking_action($1,$2,$3,80) AS value",
          [kind, slot, id],
        );
        return rows[0].value;
      });
    await t.test("summary does not expose owner ids", async () => {
      const result = await as(alice, () =>
        db.query("SELECT public.sepcs_parking_summary() AS value"),
      );
      assert.equal(result.rows[0].value.length, 4);
      assert.equal(JSON.stringify(result.rows).includes(alice), false);
    });
    await t.test(
      "reservations serialize claims and preserve request results",
      async () => {
        const id = randomUUID();
        const first = await action(alice, "reserve", "A01", id);
        await assert.rejects(action(bob, "reserve"), /SLOT_BUSY/);
        assert.deepEqual(await action(alice, "reserve", "A01", id), first);
        await assert.rejects(
          action(alice, "reserve", "A02", id),
          /IDEMPOTENCY_CONFLICT/,
        );
        await assert.rejects(
          action(alice, "reserve", "A02"),
          /ALREADY_CLAIMED/,
        );
      },
    );
    await t.test("another user cannot cancel a reservation", async () => {
      await assert.rejects(action(bob, "cancel-reservation"), /NOT_OWNER/);
    });
    await t.test(
      "start creates one session and command for repeated requests",
      async () => {
        const id = randomUUID();
        const first = await action(alice, "start-session", "A01", id);
        const retry = await action(alice, "start-session", "A01", id);
        assert.deepEqual(first, retry);
        const { rows } = await db.query(
          "SELECT count(*)::int AS count FROM public.sepcs_device_commands",
        );
        assert.equal(rows[0].count, 1);
      },
    );
    await t.test("other user cannot stop or close a session", async () => {
      await assert.rejects(action(bob, "stop-charge"), /NOT_OWNER/);
      await assert.rejects(action(bob, "finish-session"), /NOT_OWNER/);
    });
    await t.test("RLS hides other users sessions and commands", async () => {
      const result = await as(bob, () =>
        db.query("SELECT * FROM public.sepcs_parking_sessions"),
      );
      assert.equal(result.rows.length, 0);
      const commands = await as(bob, () =>
        db.query("SELECT * FROM public.sepcs_device_commands"),
      );
      assert.equal(commands.rows.length, 0);
      await assert.rejects(
        as(bob, () =>
          db.exec(
            "UPDATE public.sepcs_parking_slots SET active_session=NULL WHERE id='A01'",
          ),
        ),
        /permission denied/,
      );
    });
    await t.test(
      "only command owner can claim and one claimant wins",
      async () => {
        const { rows } = await db.query(
          "SELECT id FROM public.sepcs_device_commands LIMIT 1",
        );
        const id = rows[0].id;
        const wrong = await as(bob, () =>
          db.query("SELECT public.sepcs_claim_command($1) AS value", [id]),
        );
        assert.equal(wrong.rows[0].value, null);
        const first = await as(alice, () =>
          db.query("SELECT public.sepcs_claim_command($1) AS value", [id]),
        );
        assert.equal(first.rows[0].value.dispatch_state, "SENDING");
        const again = await as(alice, () =>
          db.query("SELECT public.sepcs_claim_command($1) AS value", [id]),
        );
        assert.equal(again.rows[0].value, null);
        await as(alice, () =>
          db.query("SELECT public.sepcs_finish_command($1,'PUBLISHED')", [id]),
        );
      },
    );
    await t.test(
      "closing frees the slot without altering physical charging history",
      async () => {
        const stop = await action(alice, "stop-charge");
        await assert.rejects(
          action(alice, "finish-session"),
          /COMMAND_PENDING/,
        );
        await as(alice, () =>
          db.query("SELECT public.sepcs_claim_command($1)", [stop.commandId]),
        );
        await as(alice, () =>
          db.query("SELECT public.sepcs_finish_command($1,'PUBLISHED')", [
            stop.commandId,
          ]),
        );
        await action(alice, "finish-session");
        await action(bob, "reserve");
      },
    );
    await t.test(
      "expired reservations can be claimed by another user",
      async () => {
        await db.exec(
          "UPDATE public.sepcs_parking_slots SET reserved_until=now()-interval '1 second' WHERE id='A01'",
        );
        const result = await action(alice, "reserve");
        assert.equal(result.status, "RESERVED");
      },
    );
    await t.test("unauthenticated RPC is rejected", async () => {
      await assert.rejects(
        as("", () =>
          db.query(
            "SELECT public.sepcs_parking_action('reserve','A04',$1,80)",
            [randomUUID()],
          ),
        ),
        /UNAUTHENTICATED/,
      );
    });
  } finally {
    await db.close();
  }
});
