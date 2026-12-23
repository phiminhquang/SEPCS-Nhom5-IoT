import test from "node:test";
import assert from "node:assert/strict";
import {
  mkdtemp,
  mkdir,
  copyFile,
  writeFile,
  readFile,
  cp,
  rm,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { execFileSync } from "node:child_process";
import dotenv from "dotenv";
import { databaseFiles } from "../../scripts/database-files.js";
test("setup generates missing private keys once and preserves existing configuration", async () => {
  const root = await mkdtemp(join(tmpdir(), "sepcs-setup-"));
  try {
    await writeFile(join(root, "package.json"), '{"type":"module"}');
    await mkdir(join(root, "node_modules"), { recursive: true });
    await cp(
      new URL("../../node_modules/dotenv", import.meta.url),
      join(root, "node_modules/dotenv"),
      { recursive: true, dereference: true },
    );
    for (const file of [
      ...databaseFiles,
      "scripts/setup.js",
      "scripts/database-files.js",
      "scripts/database-bundle.js",
    ]) {
      await mkdir(dirname(join(root, file)), { recursive: true });
      await copyFile(
        new URL("../../" + file, import.meta.url),
        join(root, file),
      );
    }
    await writeFile(
      join(root, ".env.example"),
      "PORT=3001\nSUPABASE_URL=https://example.test\nJWT_SECRET=\nJWT_REFRESH_SECRET=\nAUTH_ENCRYPTION_KEY=\n",
    );
    const run = () =>
      execFileSync(process.execPath, [join(root, "scripts/setup.js")], {
        cwd: root,
        encoding: "utf8",
      });
    const output = run(),
      before = await readFile(join(root, ".env"), "utf8"),
      env = dotenv.parse(before);
    assert.equal(Buffer.from(env.AUTH_ENCRYPTION_KEY, "base64").length, 32);
    assert.ok(env.JWT_SECRET.length >= 32);
    assert.notEqual(env.JWT_SECRET, env.JWT_REFRESH_SECRET);
    for (const key of [
      "JWT_SECRET",
      "JWT_REFRESH_SECRET",
      "AUTH_ENCRYPTION_KEY",
    ])
      assert.equal(output.includes(env[key]), false);
    assert.equal(env.SUPABASE_URL, "https://example.test");
    run();
    assert.equal(await readFile(join(root, ".env"), "utf8"), before);
    const bundle = await readFile(join(root, "database/INSTALL.sql"), "utf8");
    assert.match(bundle, /sepcs_parking_summary/);
    assert.match(bundle, /sepcs_create_jwt_session/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
