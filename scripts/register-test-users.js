// Tự động ĐĂNG KÝ N tài khoản (mặc định user1 … user5) qua đúng form "Register" của Web (giống người dùng bấm tay).
// Mật khẩu lấy từ biến môi trường TEST_USER_PASSWORD (bạn tự đặt) — không lưu vào file, không in ra.
//   $env:TEST_USER_PASSWORD = '...'; node scripts/register-test-users.js           (chạy ẩn)
//   node scripts/register-test-users.js --show                                     (mở cửa sổ để xem)
//   node scripts/register-test-users.js --count 20                 → user1 … user20
//   node scripts/register-test-users.js --from 6 --to 12           → user6 … user12
//   node scripts/register-test-users.js --prefix test --count 3    → test1 … test3
//   --base http://127.0.0.1:3001   (địa chỉ Web, mặc định máy này)
// Mỗi tài khoản dùng 1 phiên trình duyệt riêng (không dính đăng nhập của tài khoản trước).
import { chromium } from "playwright";

const arg = (name, def) => {
  const i = process.argv.indexOf(name);
  return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : def;
};
const BASE = arg("--base", process.env.WEB_BASE_URL || "http://127.0.0.1:3001");
const PREFIX = String(arg("--prefix", "user")).replace(/[^a-z0-9_.-]/gi, "") || "user";
const FROM = Math.max(1, Number(arg("--from", 1)) || 1);
const TO = process.argv.includes("--count") ? FROM + Math.max(1, Number(arg("--count", 5)) || 1) - 1 : Number(arg("--to", 5)) || 5;
const SHOW = process.argv.includes("--show");

async function registerOne(browser, n, password) {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  try {
    await page.goto(`${BASE}/signup`, { waitUntil: "domcontentloaded" });
    await page.getByLabel("Họ và tên").fill(`Người dùng thử ${PREFIX}${n}`);
    await page.getByLabel("Tên đăng nhập", { exact: true }).fill(`${PREFIX}${n}`);
    const pw = page.locator('input[type="password"]');
    await pw.nth(0).fill(password);
    await pw.nth(1).fill(password);
    await page.getByRole("button", { name: "Đăng ký" }).click();
    // Thành công: rời trang /signup. Thất bại: form hiện thông báo lỗi.
    const ok = await page.waitForURL((u) => !u.pathname.startsWith("/signup"), { timeout: 15000 }).then(() => true, () => false);
    if (ok) return { n, ok: true, msg: `đăng ký xong → ${new URL(page.url()).pathname}` };
    const err = await page.locator('[role="alert"], .auth-error, .form-error, .error').first().textContent().catch(() => "");
    return { n, ok: false, msg: (err || "không rời trang đăng ký (xem --show)").trim() };
  } finally {
    await ctx.close();
  }
}

async function main() {
  const password = process.env.TEST_USER_PASSWORD || "";
  if (password.length < 8) {
    console.error("Đặt mật khẩu trước (≥ 8 ký tự):  $env:TEST_USER_PASSWORD = '...'");
    process.exit(1);
  }
  // Dùng Edge có sẵn trên Windows (không cần tải Chromium); đặt PLAYWRIGHT_CHROMIUM_EXECUTABLE để dùng trình duyệt khác
  const exe = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
  const browser = await chromium.launch({
    headless: !SHOW,
    slowMo: SHOW ? 150 : 0,
    ...(exe ? { executablePath: exe } : { channel: "msedge" }),
  });
  let fail = 0;
  try {
    for (let n = FROM; n <= TO; n++) {
      const r = await registerOne(browser, n, password);
      if (!r.ok) fail++;
      console.log(`${r.ok ? "✓" : "✗"} ${PREFIX}${r.n}: ${r.msg}`);
    }
  } finally {
    await browser.close();
  }
  console.log(fail ? `${fail} tài khoản lỗi (đã tồn tại thì bỏ qua được).` : `Đăng nhập Web bằng ${PREFIX}${FROM} … ${PREFIX}${TO} và mật khẩu vừa đặt.`);
  process.exit(fail ? 1 : 0);
}

main().catch((e) => {
  console.error("Lỗi:", e.message);
  process.exit(1);
});
