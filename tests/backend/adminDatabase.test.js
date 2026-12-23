import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { PGlite } from "@electric-sql/pglite";
import { escapeRegex } from "../../src/models/historyModel.js";
const admin = "11111111-1111-4111-8111-111111111111",
  driver = "22222222-2222-4222-8222-222222222222";
test("admin search, command review, alerts and role migrations", async (t) => {
  const db = new PGlite();
  try {
    await db.exec(`CREATE SCHEMA auth;CREATE TABLE auth.users(id uuid PRIMARY KEY);CREATE ROLE anon;CREATE ROLE authenticated;
   CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
   GRANT USAGE ON SCHEMA public,auth TO authenticated;
   INSERT INTO auth.users VALUES ('${admin}'),('${driver}');
   CREATE TABLE public.user_profiles(id uuid PRIMARY KEY,role text,watched_slot text,username text,email text,full_name text,created_at timestamptz DEFAULT now());
   INSERT INTO public.user_profiles(id,role,watched_slot,email,full_name) VALUES ('${admin}','admin','ALL','admin@example.test','Admin'),('${driver}','user','A01','driver@example.test','Nguyễn Văn A');
   CREATE TABLE public.telemetry_logs(id bigint PRIMARY KEY,created_at timestamptz,slot_id text,occupancy text,alignment text,cable_state text,fsm_state text);
   CREATE TABLE public.charging_sessions(id bigint PRIMARY KEY,started_at timestamptz,slot_id text,stop_reason text,start_soc integer NOT NULL DEFAULT 0,end_soc integer,target_soc integer NOT NULL DEFAULT 80,energy_kwh numeric DEFAULT 0);
   CREATE TABLE public.safety_events(id bigint PRIMARY KEY,created_at timestamptz,slot_id text,severity text,event_type text,message text);
   INSERT INTO public.safety_events VALUES(1,'2026-12-16T12:00:00Z','A01','CRITICAL','GAS','Gas+ALARM (A01)'),(2,'2026-12-16T13:00:00Z','A02','WARN','SENSOR','Normal[2]'),(3,'2026-12-16T14:00:00Z','ALL','INFO','RECOVERY','Recovered');`);
    const migrations = [
      "001_parking.sql",
      "002_history_and_review.sql",
      "003_user_alerts.sql",
      "004_admin_users.sql",
      "005_measured_sessions.sql",
    ];
    for (let repeat = 0; repeat < 2; repeat++)
      for (const name of migrations)
        await db.exec(
          await readFile(
            new URL("../../database/migrations/" + name, import.meta.url),
            "utf8",
          ),
        );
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
    const search = (user, q = "", slot = null, limit = 50, offset = 0) =>
      as(user, async () => {
        const { rows } = await db.query(
          "SELECT public.sepcs_search_history('safety',$1,$2,NULL,NULL,$3,$4) AS result",
          [escapeRegex(q), slot, limit, offset],
        );
        return rows[0].result;
      });
    await t.test("non-admin cannot query system-wide history", () =>
      assert.rejects(search(driver), /FORBIDDEN/),
    );
    await t.test(
      "PostgreSQL regex matches escaped punctuation literally",
      async () => {
        const result = await search(admin, "Gas+ALARM (A01)");
        assert.equal(result.total, 1);
        assert.equal(result.data[0].id, 1);
        assert.equal((await search(admin, ".*")).total, 0);
        assert.equal(
          (await search(admin, "'; DROP TABLE safety_events;--")).total,
          0,
        );
      },
    );
    await t.test(
      "SQL pagination reports total and keeps ordering stable",
      async () => {
        const result = await search(admin, "", null, 1, 1);
        assert.equal(result.total, 3);
        assert.equal(result.data[0].id, 2);
        assert.equal((await search(admin, "", "A01")).total, 1);
      },
    );
    await t.test(
      "table identifiers are whitelisted before dynamic SQL",
      async () => {
        await assert.rejects(
          as(admin, () =>
            db.query("SELECT public.sepcs_search_history($1)", [
              "safety; DROP TABLE user_profiles",
            ]),
          ),
          /INVALID_REQUEST/,
        );
      },
    );
    await t.test(
      "driver alerts are filtered by watched slot and read state is private",
      async () => {
        const result = await as(driver, () =>
          db.query("SELECT public.sepcs_user_alerts() AS result"),
        );
        assert.deepEqual(
          result.rows[0].result.map((a) => Number(a.id)),
          [3, 1],
        );
        await assert.rejects(
          as(driver, () => db.query("SELECT public.sepcs_read_alert(2)")),
          /NOT_FOUND/,
        );
        await as(driver, () => db.query("SELECT public.sepcs_read_alert(1)"));
        const mine = await as(driver, () =>
          db.query("SELECT public.sepcs_user_alerts() AS result"),
        );
        assert.ok(mine.rows[0].result.find((a) => Number(a.id) === 1).read_at);
        const others = await as(admin, () =>
          db.query("SELECT public.sepcs_user_alerts() AS result"),
        );
        assert.equal(
          others.rows[0].result.find((a) => Number(a.id) === 1).read_at,
          null,
        );
      },
    );
    let commandId;
    await t.test(
      "command review requires admin and expected current state",
      async () => {
        const request = await as(driver, () =>
          db.query(
            "SELECT public.sepcs_parking_action('start-session','A01',$1,80) AS result",
            [randomUUID()],
          ),
        );
        commandId = request.rows[0].result.commandId;
        await assert.rejects(
          as(driver, () =>
            db.query(
              "SELECT public.sepcs_review_command($1,'QUEUED','checked')",
              [commandId],
            ),
          ),
          /FORBIDDEN/,
        );
        await assert.rejects(
          as(admin, () =>
            db.query(
              "SELECT public.sepcs_review_command($1,'UNKNOWN','checked')",
              [commandId],
            ),
          ),
          /COMMAND_CHANGED/,
        );
        await as(admin, () =>
          db.query(
            "SELECT public.sepcs_review_command($1,'QUEUED','Đã đối chiếu tại ô đỗ')",
            [commandId],
          ),
        );
        const { rows } = await db.query(
          "SELECT dispatch_state,reviewed_by FROM public.sepcs_device_commands WHERE id=$1",
          [commandId],
        );
        assert.equal(rows[0].dispatch_state, "REVIEWED");
        assert.equal(rows[0].reviewed_by, admin);
      },
    );
    await t.test("last administrator cannot be demoted", async () => {
      await assert.rejects(
        as(admin, () =>
          db.query("SELECT public.sepcs_set_user_role($1,'user')", [admin]),
        ),
        /LAST_ADMIN/,
      );
    });
    await t.test("role updates are authorized and audited", async () => {
      await assert.rejects(
        as(driver, () =>
          db.query("SELECT public.sepcs_set_user_role($1,'admin')", [driver]),
        ),
        /FORBIDDEN/,
      );
      await as(admin, () =>
        db.query("SELECT public.sepcs_set_user_role($1,'admin')", [driver]),
      );
      const { rows } = await db.query("SELECT * FROM public.sepcs_role_audit");
      assert.equal(rows.length, 1);
      assert.equal(rows[0].subject_id, driver);
    });
  } finally {
    await db.close();
  }
});
