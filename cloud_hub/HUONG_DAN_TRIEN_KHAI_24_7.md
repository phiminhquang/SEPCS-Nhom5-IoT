> Hướng dẫn phần cứng và MQTT. Web hiện dùng React trong `src/views` và Express MVC, chạy bằng `yarn dev` trên cổng 3001. Xem README gốc để chạy phiên bản hiện tại.

# Hướng dẫn triển khai & vận hành SEPCS 24/7 (Chuẩn `P0 → P5`)

Tài liệu tổng hợp quy trình nạp mạch, chạy cổng hợp nhất, khóa bảo mật **EMQX ACL** và đưa giao diện **Web SEPCS** lên đường dẫn online 24/7 (mở được từ điện thoại / máy tính ở bất kỳ đâu).

---

## 1. Danh mục tệp thành phẩm

| Lớp | Tệp | Vai trò |
| :--- | :--- | :--- |
| **Lớp 1–2 (Wokwi Demo)** | `firmware/demo/demo.ino` | Bản mô phỏng Wokwi chuẩn `P0 → P5` (`TRIG D12`, `Relay D2`, `4×PWM D5/D18/D19/D21`, `Còi Active-HIGH`) |
| **Sơ đồ & Thư viện Wokwi** | `firmware/demo/diagram.json`, `firmware/demo/libraries.txt` | Sơ đồ Wokwi đầy đủ + 4 thư viện `PubSubClient`, `OneWire`, `DallasTemperature`, `ESP32Servo` |
| **Lớp 1–2 (ESP32 Thật)** | `firmware/esp32/esp_slave/esp_slave.ino`, `firmware/esp32/esp_slave/libraries.txt` | Bản nạp mạch bàn ESP32 thật theo `BAN-GIAO-SO-DO-MACH-ESP32.html` (`TRIG D23`, `Relay D22`, `Còi Active-LOW`, `MQ-135` chia áp, hỗ trợ OLED `SH1106` `D21/D32`) |
| **Lớp 3–4 (Cổng hợp nhất)** | `cloud_hub/sepcs_cloud_hub.py` & `cloud_hub/start_sepcs_hub.bat` | Nhận ảnh/sự kiện `Camera_Vision` (`:18891`), hợp nhất LAN UDP & EMQX, chụp ảnh JPEG P2, ghi Supabase 24/7 |
| **Lớp 4 (CSDL 24/7)** | `cloud_hub/supabase_schema.sql`, `cloud_hub/supabase_auth_roles.sql` | Bảng `telemetry_logs`, `charging_sessions`, `safety_events`, `user_profiles`, `user_charging_history` + RLS |
| **Lớp 5 (Web SEPCS)** | `src/views/`, `src/controllers/`, `src/models/`, `server.js` | Giao diện realtime EMQX + Supabase, thanh `P0 → P5`, ảnh từ chối P2, banner Fail-Safe che Camera |

---

## 2. Thứ tự khởi chạy thực tế (4 bước)

### Bước 1 — Chạy mô phỏng Wokwi hoặc nạp mạch ESP32 thật
1. **Nếu chạy mô phỏng Wokwi:** mở `firmware/demo/demo.ino` (dán vào `sketch.ino`) kèm `firmware/demo/diagram.json` và `firmware/demo/libraries.txt`.
2. **Nếu nạp mạch ESP32 thật:** mở `firmware/esp32/esp_slave/esp_slave.ino` bằng Arduino IDE, cài các thư viện trong `firmware/esp32/esp_slave/libraries.txt` và đổi `WIFI_SSID` / `WIFI_PASS` ở Mục 1 sang Wi-Fi 2.4 GHz thực tế *(có thể chỉnh `ACTIVE_ULTRASONIC_COUNT` = `3` hoặc `4`, bật `ENABLE_OLED_SH1106 = 1` nếu đã gắn OLED `SH1106` chân `D21/D32`)*.
3. Kiểm tra khóa kết nối ở đầu file (đã điền sẵn cho hệ thống hiện tại; nếu luôn chạy `sepcs_cloud_hub.py` có thể đặt `#define ENABLE_SUPABASE_PUSH 0` để giảm trễ mạng cho ESP32):
   - `MQTT_PASS`: mật khẩu tài khoản `sepcs_device` trên EMQX.
   - `SUPABASE_API_KEY`: khóa `sb_publishable_...` trên Supabase.
4. Kiểm tra Serial Monitor (`115200 baud`) thấy:
   - `[EMQX] Ket noi ... THANH CONG!`
   - `>> UU TIEN: [P5] ...`

### Bước 2 — Chạy Cổng hợp nhất (`sepcs_cloud_hub.py`)
1. Chạy `cloud_hub/start_sepcs_hub.bat` (lần đầu nhập mật khẩu `sepcs_device` và khóa `sb_publishable_...` → tự lưu vào `cloud_hub/.env.local`, đã được `.gitignore` chặn đẩy lên Git).
2. Kiểm tra màn hình hiện `[EMQX] Da ket noi TLS ...` và kiểm tra sức khỏe tại:
   - `http://127.0.0.1:18891/api/hub/health`

### Bước 3 — Mở `Camera_Vision` (không cần sửa mã nguồn)
- Chạy ứng dụng `Camera_Vision` như bình thường. `web_bridge.py` tự động đẩy kết quả về `http://127.0.0.1:18891/api/camera-slots` ngay khi có thay đổi (`~5–20 ms`) và gửi nhịp tim nền mỗi `4,5s`.
- Hub sẽ tự đẩy đủ **5 cờ** (`camOccupied`, `camCable`, `camAligned`, `camOccluded`, `camPccc`) sang ESP32 và đẩy dữ liệu + ảnh P2 lên Web SEPCS qua EMQX.

### Bước 4 — Mở Web SEPCS
- **Trên máy tính cục bộ:** chạy `yarn dev` tại thư mục gốc rồi mở `http://127.0.0.1:3001/`. Python Hub tại cổng 18891 chỉ xử lý API camera và thiết bị.
- **Trên điện thoại / máy khác (online 24/7):** mở link **Vercel** của bạn (mục 4 bên dưới), vào **`Cảm biến → ESP32 → EMQX Cloud`**:
  - URL: `wss://m116b616.ala.asia-southeast1.emqxsl.com:8084/mqtt`
  - Prefix: `sepcs/v1/lot1`
  - Username: `sepcs_web` + Password của bạn → bấm **`Kết nối EMQX`**.
  - Mục Supabase: nhập URL `https://sqadoiwublxjkuuubyku.supabase.co` + khóa `sb_publishable_...` → bấm **`Lưu & Đồng bộ DB`**.
  - Đặt thêm **Mã PIN điều khiển nhóm** rồi bấm **`Tạo link chia sẻ nhóm`** để gửi cho thành viên trong nhóm mở 1 chạm.

---

## 3. Khóa bảo mật Authorization (ACL) trên EMQX Cloud

Vào bảng điều khiển **EMQX Cloud → Access Control → Authorization → Built-in Database** và tạo đúng bảng quyền tối thiểu sau (chặn người ngoài gửi lệnh bậy sang mạch):

| STT | Username | Permission | Action | Topic | Ghi chú |
| :-: | :--- | :---: | :---: | :--- | :--- |
| 1 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/status` | ESP32 gửi trạng thái + `P0..P5` |
| 2 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/lwt` | ESP32 báo online/offline tự động |
| 3 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/hub_lwt` | Hub báo online/offline tự động |
| 4 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/camera` | Hub đẩy trạng thái Camera AI |
| 5 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/alert_photo` | Hub đẩy ảnh JPEG từ chối P2 |
| 6 | `sepcs_device` | **Allow** | Publish & Subscribe | `sepcs/v1/lot1/control` | Hub gửi 5 cờ Camera; ESP32 nhận lệnh |
| 7 | `sepcs_device` | **Allow** | Subscribe | `sepcs/v1/lot1/status` | Hub đọc trạng thái ESP32 ghi Supabase |
| 8 | `sepcs_device` | **Allow** | Subscribe | `sepcs/v1/lot1/lwt` | Hub theo dõi mất mạch ESP32 |
| 9 | `sepcs_device` | **Allow** | Publish | `sepcs/v1/lot1/fused` | Hub đẩy gói hợp nhất Camera + ESP32 |
| 10 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/status` | Web xem cảm biến & `P0..P5` |
| 11 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/lwt` | Web xem trạng thái mạch online/offline |
| 12 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/hub_lwt` | Web xem trạng thái Cloud Hub online/offline |
| 13 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/fused` | Web nhận gói hợp nhất Camera + ESP32 |
| 14 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/camera` | Web xem Camera AI realtime |
| 15 | `sepcs_web` | **Allow** | Subscribe | `sepcs/v1/lot1/alert_photo` | Web nhận ảnh từ chối đỗ lệch P2 |
| 16 | `sepcs_web` | **Allow** | Publish | `sepcs/v1/lot1/control` | Node gửi lệnh điều khiển sau khi xác thực và kiểm tra quyền |
| 17 | `sepcs_web` | **Allow** | Publish & Subscribe | `sepcs/v1/lot1/admin_feed` | Admin chia sẻ trạng thái mô phỏng |
| 18 | *(All / Default)* | **Deny** | All | `#` | Chặn mọi topic ngoài danh sách |

---

## 4. Đưa Web SEPCS lên Vercel Online 24/7 (Đã cấu hình sẵn `vercel.json` + `.vercelignore`)

> **Lưu ý trước khi push Git công khai:** Kiểm tra không có tệp `.env.local` và cân nhắc ẩn thông tin Wi-Fi/khóa riêng trong `firmware/demo/demo.ino` và `firmware/esp32/esp_slave/esp_slave.ino` nếu đẩy lên kho công khai.

1. Vào [vercel.com](https://vercel.com), chọn **Add New → Project** và import repository GitHub này.
2. Giữ nguyên **Root Directory** là `.` (thư mục gốc dự án — đã có sẵn `vercel.json` trỏ `outputDirectory: "dist"` + rewrites + header chống cache cũ, và `.vercelignore` loại bỏ `camera_vision/`, `firmware/`, `cloud_hub/`, `docs/` để deploy chỉ trong vài giây).
3. **Framework Preset:** `Vite`, Build Command `yarn build`, Output Directory `dist`. Đặt VITE_API_URL tới backend Node. Để chạy toàn bộ React và Node cùng máy chủ, dùng `yarn build` rồi `yarn start` thay cho triển khai giao diện tĩnh. Bấm **Deploy**.
4. Sau khi có domain thật (vd `https://sepcs.vercel.app/`), điền vào biến `SEPCS_WEB_URL` trong `cloud_hub/.env.local` để email cảnh báo sự cố trỏ đúng link Web của bạn.

---

## 5. Kịch bản kiểm tra nhanh trước khi chấm đồ án

1. **Standby Zero-Power (`P5`):** Cả 4 ô trống (`> 10 cm` đủ `3s`) → Relay `D2` tự ngắt, Quạt `25%`, 4 đầu đo nhiệt ngủ `-- °C`.
2. **Xác nhận HC-SR04 30s (`P2`):** Đưa vật cản `≤ 5 cm` vào ô `A01` → đếm `0 → 30s` rồi mới xác nhận `CO XE` (rút ra trước 30s tự hủy đếm).
3. **Từ chối đỗ lệch + chụp ảnh (`P2`):** Đặt xe lệch/chéo + cắm súng → trụ `0% PWM`, đầu đo nhiệt ngủ `-- °C`, ảnh JPEG đóng dấu `[P2]` tự bật lên Web; chỉnh thẳng vạch → tự xóa cảnh báo & cấp sạc `100%`.
4. **Fail-Safe che Camera (`P2`):** Khi `A01` đang sạc mà che ống kính (`occluded = true`) → `A01` **vẫn tiếp tục sạc**, nhưng xe mới vào `A02` bị chặn ở `0% PWM` kèm banner vàng `P2 · FAIL-SAFE`.
5. **Giảm tốc nhiệt (`P3 > P4`):** Tăng nhiệt súng `A01` lên `45°C` → `A01` giảm còn `50% PWM`, Quạt khóa sàn `≥ 50%` (bấm `0%` hay `25%` trên Web đều bị chặn).
6. **PCCC khẩn cấp (`P0 > P4`):** Tăng nhiệt `≥ 60°C` (hoặc `RoR ≥ 0,5°C/s` hoặc Gas `≥ 3900 ADC`) → cắt Relay `D2`, cắt 4 trụ `0%`, **cưỡng bức mở Barie `0°` thoát hiểm**, Quạt `100%`, Còi `ON`, chặn nút `Đóng barie` & `Tắt còi` cho tới khi an toàn và thực hiện đủ 2 bước **`1. Reset → 2. Arm`**.
