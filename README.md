# SEPCS — Hệ thống Giám sát Bãi đỗ và An toàn Sạc Xe điện

> **Học phần:** Dự án IoT và Ứng dụng (`ELT3244_1`) — Khoa Điện tử – Viễn thông, Trường Đại học Công nghệ, ĐHQGHN  
> **Giảng viên hướng dẫn:** PGS. TS. Đinh Thị Thái Mai  
> **Video trình diễn thực nghiệm (5m59s, Full HD):** https://drive.google.com/file/d/19tPAeANm9FdaO_I-j9CspW4EirfFAULU/view  
> **Nhóm thực hiện — Nhóm 5:** Phí Minh Quang (`23021888`), Dư Trần Trung Kiên (`23021841`), Phạm Trung Sỹ (`23020869`), Nguyễn Hải Nam (`23021870`)

SEPCS (*Smart Electric Parking & Charging Safety*) là hệ thống IoT lai biên – đám mây giám sát bốn ô đỗ/sạc xe điện (`A01–A04`), kết hợp vi điều khiển biên **ESP32**, Gateway **ESP8266**, **Thị giác máy tính (YOLO11s-seg + bộ dò đầu sạc)**, **MQTT LAN (Mosquitto)** và **ứng dụng web React + Express MVC + Supabase**. Toàn bộ cơ chế bảo vệ an toàn 6 mức (`P0–P5`) chạy độc lập trực tiếp trên ESP32, duy trì vận hành ngay cả khi mất Internet, mất Gateway hoặc gián đoạn Camera.

---

## 1. Cấu trúc mã nguồn

```text
SEPCS_Nhom5_Code/
├── firmware/           # Firmware ESP32 (bộ điều khiển trung tâm P0–P5, cảm biến, PWM) & ESP8266 (Gateway MQTT/ESP-NOW)
│   ├── esp32/esp_slave/        # Mã nguồn chính ESP32 DevKit V1 (4×HC-SR04, 4×DS18B20, MQ-2, Relay, Servo, Quạt, Còi, OLED)
│   ├── esp8266/esp_master/     # Mã nguồn Gateway ESP8266 NodeMCU (cầu nối ESP-NOW ↔ Mosquitto LAN & OLED phụ)
│   ├── shared/                 # Giao thức gói tin dùng chung (CommandProtocol.h)
│   ├── demo/                   # Bản mô phỏng Wokwi tham chiếu
│   ├── SO_DO_CHAN_CAM.md       # Bảng phân bổ chân GPIO chi tiết
│   └── HUONG_DAN_CAU_TRUC_FIRMWARE.md
├── camera_vision/      # Khối Thị giác máy tính tại biên (Python, OpenCV, ONNX/YOLO11s-seg)
│   ├── app.py                  # Ứng dụng giám sát 4 ô, barie tự động 3 vùng và gửi UDP tới ESP32
│   ├── core/                   # Nhận diện xe, tư thế đỗ (lệch/chéo), dò đầu sạc (dải tối + hỗ trợ băng vàng demo)
│   ├── config/                 # Cấu hình ROI 4 ô, vùng barie, trụ sạc và camera
│   ├── models/                 # Các mô hình AI đã huấn luyện (.onnx / .pt)
│   ├── tests/                  # Bộ kiểm thử tự động Camera Vision (83+ bài kiểm thử)
│   └── tools/                  # Công cụ đánh giá thực nghiệm và phát lại phiên ghi hình
├── cloud_hub/          # Python Hub trung gian: tổng hợp trạng thái MQTT/UDP/Camera và ghi dữ liệu lên Supabase
├── broker/             # Cấu hình máy chủ MQTT nội bộ Mosquitto LAN (cổng 1883)
├── src/                # Ứng dụng Web SEPCS (Node.js Express MVC + giao diện React tích hợp 1 cổng HTTP :3001)
│   ├── config/ models/ controllers/ routes/ middlewares/ services/ validators/
│   └── views/                  # Giao diện React (Khách, Người dùng đăng nhập, Quản trị viên)
├── database/           # Schema PostgreSQL / Supabase (INSTALL.sql & migrations 001–007)
├── launcher/           # Giao diện điều khiển phần cứng & script khởi chạy nhanh trên Windows
├── scripts/            # Công cụ khởi tạo khóa JWT, cấu hình Wi-Fi/MQTT LAN, nạp mạch và chẩn đoán hệ thống
├── tests/              # Bộ kiểm thử tự động cho Web Backend, Python Hub và trình duyệt (Playwright)
├── docs/               # Tài liệu kỹ thuật (cài đặt, luồng xử lý, protocol ACK v3, xác thực JWT, kiểm thử)
├── server.js           # Điểm khởi chạy máy chủ Express + Socket.IO + Vite
├── package.json        # Quản lý gói và các lệnh chạy/kiểm thử (Node.js ≥ 22, Yarn 1.22.22)
└── .env.example        # Mẫu biến môi trường (mật khẩu/khóa thật không đính kèm trong mã nguồn)
```

---

## 2. Kiến trúc và luồng hoạt động chính

- **Điều khiển biên (`ESP32 DevKit V1`):** Đọc luân phiên `4× HC-SR04` (lọc Kalman 1D + chống nhiễu chéo EWMA), `4× DS18B20` (hiệu chỉnh trung vị lưu NVS), `1× MQ-2`, chạy bộ phân xử ưu tiên **`P0–P5`**, điều khiển relay tổng, 4 nhánh tải PWM mô phỏng, quạt IRF520, còi và barie SG90.
- **Thị giác máy tính (`camera_vision/`):** Đọc luồng RTSP từ Camera IP, phân tích trạng thái có xe, tư thế đỗ (lệch vạch / đỗ chéo), trạng thái cắm/rút đầu sạc (tỷ lệ dải tối kết hợp khóa khung xoay theo góc xe, có nhánh bổ trợ băng đánh dấu màu vàng cho cấu hình trình diễn trực tiếp) và barie 3 vùng; gửi UDP LAN (`:18892`) trực tiếp tới ESP32.
- **Truyền thông nội bộ (`ESP8266` + `broker/mosquitto.conf`):** ESP32 giao tiếp hai chiều với ESP8266 qua **ESP-NOW**; ESP8266 kết nối **Mosquitto LAN (`:1883`)** đẩy trạng thái (`status`), nhận lệnh điều khiển (`control`) và phản hồi xác nhận (`ack`).
- **Dịch vụ giám sát & Web (`cloud_hub/` + `src/` + `database/`):** Luồng MVC `React View → Route → Middleware (JWT/RBAC) → Controller → Service/Model → Supabase PostgreSQL`, đồng bộ thời gian thực qua `Socket.IO` và đối chiếu ACK từng lệnh.

---

## 3. Hướng dẫn cài đặt và chạy nhanh

### Yêu cầu môi trường
- **Node.js ≥ 22** và **Yarn 1.22.22** (cho Web & Backend)
- **Python 3.10+** (cho `camera_vision/` và `cloud_hub/`)
- **Eclipse Mosquitto** (broker MQTT nội bộ cổng `1883`)
- **Arduino IDE / arduino-cli** (nếu biên dịch và nạp lại firmware ESP32/ESP8266)

### Bước 1 — Cấu hình biến môi trường & Cơ sở dữ liệu
1. Sao chép `.env.example` thành `.env` ở thư mục gốc và điền thông tin Supabase + MQTT LAN:
   ```bash
   cp .env.example .env
   yarn auth:keys
   ```
2. Áp dụng toàn bộ schema trong `database/INSTALL.sql` (hoặc chạy lần lượt `database/migrations/001` → `007`) trên Supabase SQL Editor.

### Bước 2 — Khởi chạy MQTT Broker LAN & Web SEPCS
```bash
# Khởi chạy Mosquitto LAN theo cấu hình mẫu
mosquitto -c broker/mosquitto.conf

# Cài đặt thư viện và chạy Web Express + React tại http://127.0.0.1:3001
yarn install
yarn dev
```
*(Bản sản phẩm đóng gói: chạy `yarn build && yarn start`. Trên Windows có thể khởi chạy nhanh qua `START_SEPCS.bat` hoặc công cụ trong `launcher/`.)*

### Bước 3 — Khởi chạy Python Hub & Camera Vision
```bash
# Python Hub (đồng bộ MQTT ↔ Supabase)
pip install -r cloud_hub/requirements.txt
yarn start:hub

# Camera Vision (nhận diện 4 ô & barie 3 vùng)
pip install -r camera_vision/requirements.txt
yarn start:camera
```

### Bước 4 — Nạp Firmware (tùy chọn khi lắp mạch mới)
- Mở `firmware/esp32/esp_slave/esp_slave.ino` (chọn board **ESP32 Dev Module**) và `firmware/esp8266/esp_master/esp_master.ino` (chọn board **NodeMCU 1.0 ESP-12E**).
- Sơ đồ đấu nối chi tiết và danh sách thư viện nằm tại `firmware/SO_DO_CHAN_CAM.md` và `firmware/*/libraries.txt`.

---

## 4. Kiểm thử tự động

```bash
# Kiểm tra cú pháp JavaScript/Express/React
yarn check:syntax

# Kiểm thử unit/API Backend (Express + PGlite)
yarn test

# Kiểm tra cú pháp Python Hub & Launcher
yarn check:hub

# Kiểm thử Python Hub & giao thức
yarn test:python

# Kiểm thử toàn bộ bộ Camera Vision (đầu sạc đen + băng vàng + nhận diện bãi đỗ)
PYTHONPATH=camera_vision python3 -m unittest discover -s camera_vision/tests -p "test_*.py"
```

---

## 5. Phạm vi mô hình & tài liệu tham khảo thêm

- Trong phạm vi sa bàn mô hình an toàn phòng thí nghiệm, quá trình sạc được mô phỏng bằng bốn nhánh tải LED điều khiển PWM (chưa đo điện áp/dòng sạc điện áp cao thực).
- Tài liệu kỹ thuật chi tiết được tổ chức trong thư mục `docs/`:
  - Hướng dẫn cài đặt chi tiết: [docs/CAI-DAT.md](docs/CAI-DAT.md)
  - Kiến trúc MVC & ranh giới nghiệp vụ: [docs/TAI-CAU-TRUC-MVC.md](docs/TAI-CAU-TRUC-MVC.md)
  - Protocol ACK v3 & đối soát thiết bị: [docs/DOI-SOAT-THIET-BI.md](docs/DOI-SOAT-THIET-BI.md)
  - Luồng xử lý hệ thống & xác thực JWT: [docs/LUONG-XU-LY.md](docs/LUONG-XU-LY.md), [docs/XAC-THUC-JWT.md](docs/XAC-THUC-JWT.md)
  - Hướng dẫn kiểm thử tổng thể: [docs/KIEM-THU-TONG-THE.md](docs/KIEM-THU-TONG-THE.md)
