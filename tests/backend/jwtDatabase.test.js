import test from "node:test";
import assert from "node:assert/strict";
import { PGlite } from "@electric-sql/pglite";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
const alice = "11111111-1111-4111-8111-111111111111",
  bob = "22222222-2222-4222-8222-222222222222";
test("persistent Node JWT session migration", async (t) => {
  const db = new PGlite();
  try {
    await db.exec(`CREATE SCHEMA auth;CREATE TABLE auth.users(id uuid PRIMARY KEY);CREATE ROLE anon;CREATE ROLE authenticated;
 CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE SQL STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
 GRANT USAGE ON SCHEMA public,auth TO authenticated;INSERT INTO auth.users VALUES('${alice}'),('${bob}');`);
    const sql = await readFile(
      new URL(
        "../../database/migrations/006_node_jwt_sessions.sql",
        import.meta.url,
      ),
      "utf8",
    );
    await db.exec(sql);
    await db.exec(sql);
    async function as(user, fn) {
      await db.exec("RESET ROLE");
      await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)", [
        user,
      ]);
      await db.exec("SET ROLE authenticated");
      try {
        return await fn();
      } finally {
        await db.exec("RESET ROLE");
      }
    }
    const sid = randomUUID(),
      hash1 = "a".repeat(64),
      hash2 = "b".repeat(64),
      hash3 = "c".repeat(64),
      expires = new Date(
        (Math.floor(Date.now() / 1000) + 7 * 86400) * 1000,
      ).toISOString();
    await t.test("session creation uses the authenticated owner", async () => {
      await as(alice, () =>
        db.query("SELECT public.sepcs_create_jwt_session($1,$2,$3)", [
          sid,
          hash1,
          expires,
        ]),
      );
      const { rows } = await db.query(
        "SELECT user_id,refresh_hash FROM public.sepcs_jwt_sessions WHERE id=$1",
        [sid],
      );
      assert.equal(rows[0].user_id, alice);
      assert.equal(rows[0].refresh_hash, hash1);
    });
    await t.test(
      "RLS hides sessions of other users and disallows direct writes",
      async () => {
        const { rows } = await as(bob, () =>
          db.query("SELECT * FROM public.sepcs_jwt_sessions"),
        );
        assert.equal(rows.length, 0);
        await assert.rejects(
          as(alice, () =>
            db.query(
              "UPDATE public.sepcs_jwt_sessions SET revoked_at=NULL WHERE id=$1",
              [sid],
            ),
          ),
          /permission denied/,
        );
      },
    );
    await t.test(
      "another user cannot rotate or revoke the owner session",
      async () => {
        const { rows } = await as(bob, () =>
          db.query(
            "SELECT public.sepcs_rotate_jwt_session($1,$2,$3) AS result",
            [sid, hash1, hash2],
          ),
        );
        assert.equal(rows[0].result, false);
        await as(bob, () =>
          db.query("SELECT public.sepcs_revoke_jwt_session($1)", [sid]),
        );
        assert.equal(
          (
            await db.query(
              "SELECT revoked_at FROM public.sepcs_jwt_sessions WHERE id=$1",
              [sid],
            )
          ).rows[0].revoked_at,
          null,
        );
      },
    );
    await t.test(
      "refresh rotation is atomic and does not extend absolute expiry",
      async () => {
        const { rows } = await as(alice, () =>
          db.query(
            "SELECT public.sepcs_rotate_jwt_session($1,$2,$3) AS result",
            [sid, hash1, hash2],
          ),
        );
        assert.equal(rows[0].result, true);
        const row = (
          await db.query(
            "SELECT * FROM public.sepcs_jwt_sessions WHERE id=$1",
            [sid],
          )
        ).rows[0];
        assert.equal(row.refresh_hash, hash2);
        assert.equal(Date.parse(row.expires_at), Date.parse(expires));
      },
    );
    await t.test(
      "replayed refresh hashes revoke the whole session",
      async () => {
        const { rows } = await as(alice, () =>
          db.query(
            "SELECT public.sepcs_rotate_jwt_session($1,$2,$3) AS result",
            [sid, hash1, hash3],
          ),
        );
        assert.equal(rows[0].result, false);
        assert.ok(
          (
            await db.query(
              "SELECT revoked_at FROM public.sepcs_jwt_sessions WHERE id=$1",
              [sid],
            )
          ).rows[0].revoked_at,
        );
        assert.equal(
          (
            await as(alice, () =>
              db.query(
                "SELECT public.sepcs_rotate_jwt_session($1,$2,$3) AS result",
                [sid, hash2, hash3],
              ),
            )
          ).rows[0].result,
          false,
        );
      },
    );
    await t.test("new sessions can be revoked by their owner", async () => {
      const id = randomUUID();
      await as(alice, () =>
        db.query("SELECT public.sepcs_create_jwt_session($1,$2,$3)", [
          id,
          hash1,
          expires,
        ]),
      );
      await as(alice, () =>
        db.query("SELECT public.sepcs_revoke_jwt_session($1)", [id]),
      );
      assert.ok(
        (
          await db.query(
            "SELECT revoked_at FROM public.sepcs_jwt_sessions WHERE id=$1",
            [id],
          )
        ).rows[0].revoked_at,
      );
    });
    await t.test(
      "anonymous creation and invalid hashes are rejected",
      async () => {
        await assert.rejects(
          as("", () =>
            db.query("SELECT public.sepcs_create_jwt_session($1,$2,$3)", [
              randomUUID(),
              hash1,
              expires,
            ]),
          ),
          /UNAUTHENTICATED/,
        );
        await assert.rejects(
          as(alice, () =>
            db.query("SELECT public.sepcs_create_jwt_session($1,$2,$3)", [
              randomUUID(),
              "short",
              expires,
            ]),
          ),
          /INVALID_REQUEST/,
        );
      },
    );
  } finally {
    await db.close();
  }
});
