import test from "node:test";
import assert from "node:assert/strict";
import { loginSchema, signupSchema } from "../../src/validators/auth.js";
import { resolveIdentity } from "../../src/validators/identity.js";
import { userModel } from "../../src/models/userModel.js";
import { config } from "../../src/config/env.js";
test("username credentials work without @ and retain original account mapping", () => {
  for (const name of ["admin", "Admin_01", "hai.phong-07"]) {
    assert.equal(
      loginSchema.validate(
        { email: name, password: "password123" },
        { convert: false },
      ).error,
      undefined,
    );
    assert.equal(
      signupSchema.validate({
        email: name,
        password: "password123",
        confirm_password: "password123",
        full_name: "Hải Phong",
      }).error,
      undefined,
    );
    assert.equal(resolveIdentity(name), name.toLowerCase() + "@sepcs.vn");
  }
  assert.equal(
    resolveIdentity("nguyenhaiphong0711@gmail.com"),
    "nguyenhaiphong0711@gmail.com",
  );
  for (const name of [
    "ab",
    "hai phong",
    "a@",
    "a@@b.com",
    "<admin>",
    "a".repeat(33),
  ])
    assert.ok(
      loginSchema.validate({ email: name, password: "password123" }).error,
    );
});
test("username signup checks confirmation settings before creating an account", async (t) => {
  const original = {
    url: config.url,
    key: config.key,
    fetch: globalThis.fetch,
  };
  t.after(() => {
    config.url = original.url;
    config.key = original.key;
    globalThis.fetch = original.fetch;
  });
  config.url = "https://identity.example.test";
  config.key = "sb_publishable_test";
  const calls = [];
  let auto = false;
  globalThis.fetch = async (url, options) => {
    calls.push({
      url: String(url),
      body: options.body && JSON.parse(options.body),
    });
    return new Response(
      JSON.stringify(
        String(url).endsWith("/settings")
          ? { mailer_autoconfirm: auto }
          : {
              id: "11111111-1111-4111-8111-111111111111",
              email: "admin@sepcs.vn",
            },
      ),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };
  await assert.rejects(
    userModel.signup({
      email: "admin",
      password: "password123",
      full_name: "Admin",
    }),
    /tắt xác nhận email/,
  );
  assert.equal(calls.length, 1);
  auto = true;
  await userModel.signup({
    email: "Admin",
    password: "password123",
    full_name: "Admin",
  });
  assert.equal(calls.at(-1).body.email, "admin@sepcs.vn");
  calls.length = 0;
  await userModel.signup({
    email: "real@example.test",
    password: "password123",
    full_name: "User",
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.email, "real@example.test");
});

test("virtual username accounts never send recovery mail", async () => {
 await assert.rejects(userModel.recover("admin@sepcs.vn"),error=>error.status===400&&error.message.includes("quản trị viên"));
});
