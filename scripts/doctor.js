import Joi from "joi";
import { existsSync } from "node:fs";
import { config } from "../src/config/env.js";
import { tokenService } from "../src/services/authService.js";
import { assertCookieConfigured } from "../src/services/authCookieService.js";
let failed = false;
function check(label, run) {
  try {
    run();
    console.log("[OK] " + label);
  } catch (e) {
    failed = true;
    console.log("[LỖI] " + label + ": " + e.message);
  }
}
check("File .env tại thư mục gốc", () => {
  if (!existsSync(new URL("../.env", import.meta.url)))
    throw Error("Chạy yarn setup. .env.example chỉ là file mẫu.");
});
check("Node.js >= 22", () => {
  if (Number(process.versions.node.split(".")[0]) < 22)
    throw Error("Cần Node.js 22 trở lên.");
});
check("Supabase", () => {
  if (!config.url || !config.key)
    throw Error("Điền SUPABASE_URL và SUPABASE_KEY trong .env.");
  new URL(config.url);
});
check("JWT_SECRET", () => {
  if (Joi.string().min(32).required().validate(config.jwtSecret).error)
    throw Error(
      "Cần khóa ký ít nhất 32 ký tự. Chạy yarn auth:keys rồi sửa .env.",
    );
});
check("JWT_REFRESH_SECRET", () => {
  if (
    Joi.string().min(32).required().validate(config.jwtRefreshSecret).error ||
    config.jwtRefreshSecret === config.jwtSecret
  )
    throw Error("Cần khóa refresh ít nhất 32 ký tự, khác khóa access.");
});
check("AUTH_ENCRYPTION_KEY", () => {
  if (
    Joi.string().base64().required().validate(config.authEncryptionKey).error ||
    Buffer.from(config.authEncryptionKey || "", "base64").length !== 32
  )
    throw Error("Cần 32 byte dạng base64. Không dùng chuỗi hex.");
});
check("Cấu hình JWT tổng thể", () => tokenService.assertConfigured());
check("Cookie xác thực", assertCookieConfigured);
check("CLIENT_ORIGIN", () => {
  const url = new URL(config.origin);
  if (!["http:", "https:"].includes(url.protocol))
    throw Error("Chỉ dùng HTTP hoặc HTTPS.");
});
console.log(
  config.mqttEnabled
    ? "[THIẾT BỊ] MQTT đã bật; cần kiểm tra kết nối thực tế khi chạy web."
    : "[THIẾT BỊ] MQTT đang tắt. Web vẫn chạy nhưng sẽ không có trạng thái hoặc điều khiển thiết bị thật.",
);
console.log(
  "[DATABASE] Lệnh này chưa xác minh database trực tuyến. Chạy database/INSTALL.sql bằng quyền quản trị Supabase.",
);
console.log(
  "[ADMIN] Đăng ký mới mặc định là user. Quyền admin cần được cấp riêng trong database.",
);
console.log(
  "[WEB] Mở đúng CLIENT_ORIGIN đã cấu hình; localhost và 127.0.0.1 có cookie riêng.",
);
process.exitCode = failed ? 1 : 0;

if (process.env.RECONCILE_ENABLED === "true")
  check("Đối soát nền", () => {
    if (!config.serviceKey)
      throw Error(
        "Cần SUPABASE_SERVICE_ROLE_KEY riêng trên máy chủ. Không đưa khóa lên Git.",
      );
  });
console.log(
  config.reconcileEnabled
    ? "[ĐỐI SOÁT] Đã bật. Cần migration 008 và firmware protocol v3."
    : "[ĐỐI SOÁT] Chưa bật. ACK/đóng phiên tự động chưa được lưu nền.",
);
process.exitCode = failed ? 1 : 0;
