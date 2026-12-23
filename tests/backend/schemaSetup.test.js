import { buildDatabaseBundle } from "../../scripts/database-bundle.js";
import test from "node:test";
import assert from "node:assert/strict";
import { PGlite } from "@electric-sql/pglite";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
const uid = "11111111-1111-4111-8111-111111111111";
test("fresh Supabase schema setup supports Node JWT sessions and existing RLS", async () => {
  const db = new PGlite();
  try {
    await db.exec(`CREATE SCHEMA auth;CREATE TABLE auth.users(id uuid PRIMARY KEY,email text,raw_user_meta_data jsonb DEFAULT '{}'::jsonb);CREATE ROLE anon;CREATE ROLE authenticated;CREATE ROLE service_role;
 CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
 GRANT USAGE ON SCHEMA auth TO authenticated;
 INSERT INTO auth.users(id,email,raw_user_meta_data)VALUES('${uid}','driver@example.test','{"full_name":"Driver"}');`);
    const bundle = await buildDatabaseBundle();
    assert.equal(
      (
        await readFile(
          new URL("../../database/INSTALL.sql", import.meta.url),
          "utf8",
        )
      ).replace(/\r\n/g, "\n"),
      bundle,
    );
    await db.exec(bundle);
    await db.query("UPDATE public.user_profiles SET role='admin' WHERE id=$1", [
      uid,
    ]);
    await db.query(
      "UPDATE public.sepcs_parking_slots SET reservation_user=$1,reserved_until=now()+interval '5 minutes' WHERE id='A01'",
      [uid],
    );
    await db.exec(
      "INSERT INTO public.safety_events(event_type,message) VALUES('PRESERVED','Existing data')",
    );
    await db.exec(bundle);
    assert.equal(
      (
        await db.query("SELECT role FROM public.user_profiles WHERE id=$1", [
          uid,
        ])
      ).rows[0].role,
      "admin",
    );
    assert.equal(
      (
        await db.query(
          "SELECT reservation_user FROM public.sepcs_parking_slots WHERE id='A01'",
        )
      ).rows[0].reservation_user,
      uid,
    );
    assert.equal(
      (
        await db.query(
          "SELECT count(*)::int AS total FROM public.safety_events WHERE event_type='PRESERVED'",
        )
      ).rows[0].total,
      1,
    );
    await db.query("UPDATE public.user_profiles SET role='user' WHERE id=$1", [
      uid,
    ]);
    await db.exec(
      "DELETE FROM public.safety_events WHERE event_type='PRESERVED'",
    );
    await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)", [
      uid,
    ]);
    await db.exec("SET ROLE authenticated");
    const profile = await db.query(
      "SELECT id,role,full_name FROM public.user_profiles",
    );
    assert.equal(profile.rows.length, 1);
    assert.equal(profile.rows[0].role, "user");
    const sessionId = randomUUID();
    await db.query("SELECT public.sepcs_create_jwt_session($1,$2,$3)", [
      sessionId,
      "a".repeat(64),
      new Date(Date.now() + 86400000).toISOString(),
    ]);
    const session = await db.query(
      "SELECT id,user_id FROM public.sepcs_jwt_sessions",
    );
    assert.equal(session.rows[0].user_id, uid);
    await assert.rejects(
      db.query("UPDATE public.user_profiles SET role='admin' WHERE id=$1", [
        uid,
      ]),
      /permission denied/,
    );
    await db.exec("RESET ROLE");
    await db.exec(
      "INSERT INTO public.safety_events(event_type,message)VALUES('TEST','Private history')",
    );
    await db.exec("SET ROLE anon");
    await assert.rejects(
      db.query("SELECT * FROM public.safety_events"),
      /permission denied/,
    );
    await db.exec("RESET ROLE");
    await db.exec("SET ROLE authenticated");
    assert.equal(
      (await db.query("SELECT * FROM public.safety_events")).rows.length,
      0,
    );
    await db.exec("RESET ROLE");
    await db.query("UPDATE public.user_profiles SET role='admin' WHERE id=$1", [
      uid,
    ]);
    await db.exec("SET ROLE authenticated");
    assert.equal(
      (await db.query("SELECT * FROM public.safety_events")).rows.length,
      1,
    );
    await db.exec("RESET ROLE");
    const other = randomUUID();
    await db.query(
      "INSERT INTO auth.users(id,email,raw_user_meta_data)VALUES($1,$2,$3)",
      [
        other,
        "new@example.test",
        JSON.stringify({ full_name: "New Driver", role: "admin" }),
      ],
    );
    assert.equal(
      (
        await db.query("SELECT role FROM public.user_profiles WHERE id=$1", [
          other,
        ])
      ).rows[0].role,
      "user",
    );
  } finally {
    await db.close();
  }
});
