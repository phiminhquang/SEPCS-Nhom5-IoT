import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { loadEnvironment } from "../../src/config/loadEnv.js";
test("JWT key configuration can coexist with the existing Supabase environment", async () => {
  const root = await mkdtemp(join(tmpdir(), "sepcs-env-"));
  try {
    await mkdir(join(root, "cloud_hub"));
    await writeFile(
      join(root, ".env"),
      "SUPABASE_URL=\nSUPABASE_KEY=\nJWT_SECRET=root-key\nPORT=3002\n",
    );
    await writeFile(
      join(root, "cloud_hub", ".env.local"),
      "SUPABASE_URL=https://example.supabase.co\nSUPABASE_KEY=legacy-key\nPORT=18891\n",
    );
    const values = loadEnvironment(root, {});
    assert.equal(values.SUPABASE_URL, "https://example.supabase.co");
    assert.equal(values.SUPABASE_KEY, "legacy-key");
    assert.equal(values.JWT_SECRET, "root-key");
    assert.equal(values.PORT, "3002");
    const inherited = loadEnvironment(root, {
      SUPABASE_KEY: "system-key",
      PORT: "5000",
    });
    assert.equal(inherited.SUPABASE_KEY, "system-key");
    assert.equal(inherited.PORT, "5000");
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
