// Tạo (hoặc xoá) N tài khoản thử nghiệm vai trò "user" (mặc định user1 … user5; --count N, --from/--to, --prefix) (đăng nhập bằng tên user1, email nội bộ user1@sepcs.vn).
// Mật khẩu do NGƯỜI CHẠY nhập (ẩn ký tự), không lưu vào file, không in ra màn hình.
//   yarn users:test            → tạo user1…user5 (bỏ qua tài khoản đã có)
//   yarn users:test --delete   → xoá user1…user5
// Cần SUPABASE_URL và SUPABASE_SERVICE_ROLE_KEY trong .env (khoá này chỉ dùng trên máy chủ).
import { createClient } from "@supabase/supabase-js";
import { config } from "../src/config/env.js";
import { usernameDomain } from "../src/validators/identity.js";

// --count N | --from A --to B | --prefix user  (mặc định user1 … user5)
const arg = (name, def) => {
  const i = process.argv.indexOf(name);
  return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : def;
};
const PREFIX = String(arg("--prefix", "user")).replace(/[^a-z0-9_.-]/gi, "") || "user";
const FROM = Math.max(1, Number(arg("--from", 1)) || 1);
const TO = process.argv.includes("--count") ? FROM + Math.max(1, Number(arg("--count", 5)) || 1) - 1 : Number(arg("--to", 5)) || 5;
const NAMES = Array.from({ length: Math.max(0, TO - FROM + 1) }, (_, k) => `${PREFIX}${FROM + k}`);

function askHidden(question) {
  return new Promise((resolve) => {
    const { stdin, stdout } = process;
    stdout.write(question);
    let value = "";
    stdin.setRawMode?.(true);
    stdin.resume();
    stdin.setEncoding("utf8");
    const onData = (ch) => {
      if (ch === "\r" || ch === "\n" || ch === "\u0004") {
        stdin.setRawMode?.(false);
        stdin.pause();
        stdin.off("data", onData);
        stdout.write("\n");
        resolve(value);
      } else if (ch === "\u0003") {
        process.exit(1);
      } else if (ch === "\u007f" || ch === "\b") {
        value = value.slice(0, -1);
      } else {
        value += ch;
      }
    };
    stdin.on("data", onData);
  });
}

async function main() {
  if (!config.url || !config.serviceKey) {
    console.error("Thiếu SUPABASE_URL hoặc SUPABASE_SERVICE_ROLE_KEY trong .env");
    process.exit(1);
  }
  const db = createClient(config.url, config.serviceKey, { auth: { persistSession: false, autoRefreshToken: false } });
  const { data: list, error: listErr } = await db.auth.admin.listUsers({ perPage: 1000 });
  if (listErr) throw listErr;
  const byEmail = new Map(list.users.map((u) => [u.email, u]));

  if (process.argv.includes("--delete")) {
    for (const name of NAMES) {
      const u = byEmail.get(`${name}@${usernameDomain}`);
      if (!u) { console.log(`- ${name}: không có`); continue; }
      const { error } = await db.auth.admin.deleteUser(u.id);
      console.log(error ? `✗ ${name}: ${error.message}` : `✓ Đã xoá ${name}`);
    }
    return;
  }

  const password = process.env.TEST_USER_PASSWORD || (await askHidden(`Mật khẩu chung cho ${NAMES[0]}…${NAMES[NAMES.length - 1]} (≥ 8 ký tự, không hiện khi gõ): `));
  if (password.length < 8) {
    console.error("Mật khẩu phải có ít nhất 8 ký tự");
    process.exit(1);
  }
  for (const name of NAMES) {
    const email = `${name}@${usernameDomain}`;
    if (byEmail.has(email)) { console.log(`- ${name}: đã có, bỏ qua`); continue; }
    const { error } = await db.auth.admin.createUser({
      email,
      password,
      email_confirm: true,
      user_metadata: { username: name, full_name: `Người dùng thử ${name}` },
    });
    console.log(error ? `✗ ${name}: ${error.message}` : `✓ Đã tạo ${name} (vai trò user)`);
  }
  console.log(`Đăng nhập trên Web bằng tên ${NAMES[0]} … ${NAMES[NAMES.length - 1]} và mật khẩu vừa nhập.`);
}

main().catch((e) => {
  console.error("Lỗi:", e.message);
  process.exit(1);
});
