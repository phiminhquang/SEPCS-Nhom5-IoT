import test from "node:test";
import assert from "node:assert/strict";
import {
  signupSchema,
  passwordSchema,
  historyQuerySchema,
  commandSchema,
  telemetrySchema,
} from "../../src/validators/schemas.js";
import { escapeRegex } from "../../src/models/historyModel.js";
import { csv } from "../../src/services/csvService.js";
import { telemetry } from "./fixtures.js";
test("Joi rejects unknown signup fields and mismatched passwords", () => {
  const user = {
    email: "driver@example.test",
    password: "abcdef12",
    confirm_password: "abcdef12",
    full_name: "Nguyễn Văn A",
  };
  assert.equal(signupSchema.validate(user).error, undefined);
  assert.ok(signupSchema.validate({ ...user, role: "admin" }).error);
  assert.ok(
    signupSchema.validate({ ...user, confirm_password: "different" }).error,
  );
});
test("Joi signup: chi bat buoc ten dang nhap + mat khau, email va ho ten tuy chon", () => {
  const base = { username: "user7", password: "abcdef", confirm_password: "abcdef" };
  assert.equal(signupSchema.validate(base).error, undefined);
  assert.equal(signupSchema.validate({ ...base, email: "", full_name: "" }).error, undefined);
  assert.equal(signupSchema.validate({ ...base, email: "a@b.vn" }).error, undefined);
  assert.match(signupSchema.validate({ ...base, email: "khong-phai-email" }).error.message, /Email không hợp lệ/);
  assert.match(signupSchema.validate({ password: "abcdef", confirm_password: "abcdef" }).error.message, /tên đăng nhập/);
  assert.match(signupSchema.validate({ ...base, password: "abc", confirm_password: "abc" }).error.message, /ít nhất 6/);
  assert.ok(signupSchema.validate({ ...base, username: "có dấu" }).error);
});
test("Joi command alternatives reject extra properties", () => {
  assert.equal(commandSchema.validate({ action: "arm" }).error, undefined);
  assert.ok(commandSchema.validate({ action: "arm", slotId: "A01" }).error);
  assert.ok(
    commandSchema.validate({ slotId: "A01", pillarState: "DELETE" }).error,
  );
});
test("Joi history filters reject invalid ranges and excessive pages", () => {
  assert.ok(
    historyQuerySchema.validate({
      from: "2026-12-17T00:00:00Z",
      to: "2026-12-16T00:00:00Z",
    }).error,
  );
  assert.ok(historyQuerySchema.validate({ offset: 100001 }).error);
  assert.ok(historyQuerySchema.validate({ limit: 1.5 }).error);
  assert.equal(historyQuerySchema.validate({ limit: "25" }).value.limit, 25);
});
test("Joi telemetry never coerces string booleans", () => {
  const p = telemetry();
  p.slots[0].occupied = "true";
  assert.ok(telemetrySchema.validate(p, { convert: false }).error);
});
test("regex search treats SQL and regular expression punctuation literally", () => {
  const text = "A01 (gas)+[fire].*";
  const regex = new RegExp(escapeRegex(text), "i");
  assert.ok(regex.test(text));
  assert.equal(regex.test("A01 gasfire999"), false);
  assert.equal(
    escapeRegex("'; DROP TABLE safety_events;--"),
    "'; DROP TABLE safety_events;--",
  );
});
test("CSV escapes quotes and formula prefixes while retaining numeric values", () => {
  const result = csv([{ message: '=HYPERLINK("url")', temp: -2 }]);
  assert.ok(result.startsWith("\uFEFF"));
  assert.ok(result.includes('"\'=HYPERLINK(""url"")"'));
  assert.ok(result.includes('"-2"'));
});

test("Joi actuator controls accept only firmware-supported values", () => {
  for (const body of [
    { gate: "OPEN" },
    { gate: "CLOSED" },
    { gateMode: "AUTO" },
    { buzzer: "ON" },
    { buzzer: "OFF" },
    { relayMode: "ON" },
    { relayMode: "OFF" },
    { relayMode: "AUTO" },
    ...[-1, 0, 80, 100].map((fanLevel) => ({ fanLevel })),
  ])
    assert.equal(
      commandSchema.validate(body, { convert: false }).error,
      undefined,
    );
  for (const body of [
    { fanLevel: 37 },
    { fanLevel: "25" },
    { gate: "OPEN", action: "arm" },
    { gate: "BROKEN" },
    { gateMode: "MANUAL" },
    { buzzer: "TOGGLE" },
    { relayMode: "TRIP" },
    { relayMode: "ON", action: "emergency" },
    { fanLevel: 100, role: "admin" },
  ])
    assert.ok(commandSchema.validate(body, { convert: false }).error);
});
