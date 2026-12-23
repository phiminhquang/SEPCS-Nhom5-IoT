# Bảo mật và mã hóa dữ liệu SEPCS

Tài liệu mô tả đúng những gì code đang làm (kiểm tra ngày 20/12/2026). Mục 6 liệt kê các điểm còn yếu.

## 1. Tóm tắt: dữ liệu nào được bảo vệ bằng cách nào

| Dữ liệu | Lưu ở đâu | Cách bảo vệ | Trạng thái |
|---|---|---|---|
| Mật khẩu người dùng | Supabase Auth (`auth.users`) | Supabase băm bằng **bcrypt**; Web không bao giờ lưu hay nhìn thấy mật khẩu sau khi gửi | ✅ |
| Phiên Supabase (access / refresh token của nhà cung cấp) | Nằm **bên trong** JWT của SEPCS, không lưu database | Mã hóa **AES-256-GCM** (khóa `AUTH_ENCRYPTION_KEY` 32 byte), có kiểm tra toàn vẹn | ✅ |
| JWT phiên đăng nhập SEPCS | Trình duyệt | Ký **HMAC-SHA256** (`JWT_SECRET`, `JWT_REFRESH_SECRET` khác nhau, ≥ 32 ký tự). Access token sống 15 phút, refresh token 7 ngày | ✅ |
| Refresh token trong database | Bảng `sepcs_jwt_sessions` | Chỉ lưu **SHA-256** của token (`refresh_hash`, 64 ký tự hex), không lưu token thật | ✅ |
| Cookie refresh | Trình duyệt | `HttpOnly` (JavaScript không đọc được), `SameSite=Lax`, chỉ gửi tới `/api/auth`; HTTPS thì thêm `Secure` | ✅ |
| Hồ sơ, phiên đỗ, lệnh, lịch sử | Supabase PostgreSQL | **Row Level Security** trên 13/13 bảng (18 policy): mỗi người chỉ đọc dữ liệu của mình, admin đọc toàn bộ | ✅ |
| Dữ liệu trên đường truyền Web ↔ Supabase | Internet | HTTPS (TLS 1.2+) | ✅ |
| ESP32 / ESP8266 ↔ EMQX Cloud | Internet | MQTT qua **TLS cổng 8883** (`mqtts`), có tên đăng nhập / mật khẩu | ⚠️ mã hóa nhưng không kiểm chứng chỉ (mục 6) |
| ESP32 ↔ Camera / Hub trong LAN | Mạng nội bộ | UDP **không mã hóa** (cùng Wi-Fi nhà) | ⚠️ |
| Khóa bí mật (`.env`, `Secrets.h`) | Máy chủ / firmware | Không đưa lên Git (`.gitignore`); Web chỉ dùng anon key, service key chỉ ở máy chủ | ✅ |

## 2. Đăng nhập hoạt động ra sao

```mermaid
sequenceDiagram
    participant B as Trình duyệt
    participant W as Web (Node)
    participant S as Supabase Auth
    participant D as Supabase DB
    B->>W: POST /api/auth/login (tên/email + mật khẩu, HTTPS)
    W->>S: signInWithPassword
    S-->>W: access + refresh token của Supabase
    W->>W: Mã hóa 2 token Supabase bằng AES-256-GCM<br/>(nonce 12 byte ngẫu nhiên, AAD = user:session:loại)
    W->>W: Ký JWT SEPCS bằng HMAC-SHA256 (chứa token đã mã hóa)
    W->>D: sepcs_create_jwt_session(id, SHA-256(refresh JWT), hạn)
    W-->>B: access JWT (15 phút) + cookie refresh HttpOnly (7 ngày)
    B->>W: Gọi API kèm access JWT
    W->>W: Kiểm chữ ký, issuer, audience, hạn → giải mã AES-GCM lấy token Supabase
    W->>D: Truy vấn bằng token Supabase của chính người đó → RLS lọc dữ liệu
```

- **AES-256-GCM:** mỗi lần mã hóa dùng nonce ngẫu nhiên mới. Thẻ xác thực 16 byte làm mọi sửa đổi bị phát hiện. AAD (`user:session:loại`) ngăn việc lấy token của người này ghép vào JWT của người khác.
- **Xoay vòng refresh token:** mỗi lần làm mới, `sepcs_rotate_jwt_session` so khớp hash cũ rồi thay hash mới. Token cũ bị dùng lại sẽ không khớp nên bị từ chối.
- **Đăng xuất từng phiên:** trang Hồ sơ liệt kê các phiên. Đăng xuất gọi `sepcs_revoke_jwt_session`, đặt `revoked_at` cho phiên đó.

## 3. Phân quyền trong database (Row Level Security)

- Bật RLS cho cả 13 bảng. Không có policy cho phép thì mọi truy vấn đều bị chặn mặc định.
- `user_profiles`, `sepcs_parking_sessions`, `sepcs_parking_requests`, `sepcs_device_commands`, `sepcs_jwt_sessions`: người dùng chỉ thấy hàng có `user_id = auth.uid()`.
- `telemetry_logs`, `charging_sessions`, `safety_events`: từ migration 007 chỉ **admin** được đọc (`is_sepcs_admin()`); tài khoản khách bị thu quyền `SELECT`.
- Nghiệp vụ quan trọng (đặt ô, gửi lệnh, đổi quyền, ghi ACK) đi qua **27 hàm `SECURITY DEFINER`**. Mỗi hàm tự kiểm tra quyền và dữ liệu đầu vào; ví dụ `sepcs_queue_control` chỉ nhận đúng các mẫu lệnh trong danh sách cho phép. 19 lệnh `REVOKE ALL` chặn khách gọi các hàm nội bộ.
- `sepcs_role_audit` ghi lại mọi lần đổi quyền. Hàm chặn việc xóa quyền của admin cuối cùng (`LAST_ADMIN`).
- Khóa `service_role` (bỏ qua RLS) chỉ có trong `.env` của máy chủ, dùng để ghi ACK từ ESP (`RECONCILE_ENABLED=true`). Khóa này không bao giờ được gửi ra trình duyệt.

## 4. Lớp bảo vệ ở máy chủ Web

- `helmet`: Content-Security-Policy (`script-src 'self'`), `X-Frame-Options`, `nosniff`, `Referrer-Policy: no-referrer`.
- CORS chỉ cho phép `CLIENT_ORIGIN`. `authOrigin` chỉ nhận yêu cầu đăng nhập từ chính trang Web hoặc IP LAN riêng cùng máy (192.168.x.x, 10.x, 172.16–31.x).
- Giới hạn tần suất (rate limit): 30 lần đăng nhập / 15 phút, 20 thông báo desktop / phút.
- Mọi body đi vào đều được kiểm bằng Joi (`validators/`). Lệnh điều khiển chỉ nhận đúng các mẫu cho phép.

## 5. Lệnh điều khiển thiết bị an toàn ra sao

- Mỗi lệnh có `commandId`, `targetBootId` (mã phiên khởi động ESP32) và `commandSeq` tăng dần. ESP32 từ chối lệnh cũ hoặc lệnh gửi cho lần khởi động trước, rồi trả ACK (`PROCESSED`, `STALE_COMMAND`, `BOOT_MISMATCH`). Web lưu ACK vào `sepcs_device_commands` và hiển thị ở trang Đối chiếu lệnh.
- Dừng khẩn cấp (P0/P1) do firmware quyết định tại chỗ, luôn ưu tiên hơn mọi lệnh từ Web.

## 6. Điểm còn yếu và hướng sửa

| # | Điểm yếu | Rủi ro | Hướng sửa |
|---|---|---|---|
| 1 | ESP32 / ESP8266 gọi `setInsecure()` cho TLS (MQTT, Supabase) | Dữ liệu vẫn mã hóa nhưng không kiểm chứng chỉ máy chủ → có thể bị giả mạo máy chủ trong mạng | Nạp chứng chỉ gốc (root CA) của EMQX / Supabase bằng `setCACert()` |
| 2 | Tài khoản khách (`anon`) vẫn được **INSERT** vào `telemetry_logs`, `charging_sessions`, `safety_events` (policy giai đoạn lab) | Ai có anon key có thể ghi dữ liệu giả (không đọc được) | Cho Hub ghi bằng service key rồi xóa 3 policy `Device insert` cho `anon` |
| 3 | UDP trong LAN giữa ESP32 và Camera / Hub không mã hóa, không ký | Máy cùng Wi-Fi có thể gửi bản tin giả | Thêm chữ ký HMAC với khóa chung trong `Secrets.h` |
| 4 | Cookie chưa có cờ `Secure` khi chạy HTTP trong LAN | Cookie đi qua mạng không mã hóa | Chạy HTTPS (reverse proxy) và đặt `AUTH_COOKIE_SECURE=true` |
