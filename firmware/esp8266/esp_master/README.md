# Firmware ESP8266 Master (`esp_master`): cấu trúc module

Ngày 21/12/2026, file `esp8266_display.ino` (1.732 dòng) được chia thành **nhiều file theo mục** và chuyển về `firmware/esp8266/esp_master/`, file chính đổi tên thành `esp_master.ino`. Cách chia giống `main.c` + các `.c/.h` của STM32. Chức năng **không đổi**: mã ghép lại trùng từng byte với bản gốc, kích thước firmware bằng bản gốc (xem mục 4).

Board này là **Master / cổng ra Internet** của SEPCS: nói chuyện với ESP32 Slave qua **ESP-NOW**, đẩy trạng thái lên **EMQX** (MQTT có mã hóa TLS) cho Web/Hub, và hiện màn hình I2C (OLED hoặc LCD1602). ESP8266 **không cần** cùng mạng LAN với máy tính, chỉ cần Wi-Fi có Internet và **cùng kênh Wi-Fi** với ESP32.

Hướng dẫn chung cho cả hai board: [../../HUONG_DAN_CAU_TRUC_FIRMWARE.md](../../HUONG_DAN_CAU_TRUC_FIRMWARE.md). Firmware ESP32: [../../esp32/esp_slave/README.md](../../esp32/esp_slave/README.md).

## 1. Biên dịch thế nào

- **Chỉ mở và biên dịch `esp_master.ino`.** Arduino tự biên dịch **cả thư mục** `esp_master/`: các tab `sNN_*.ino` được ghép vào sau `esp_master.ino` theo thứ tự tên, `src/*.cpp` được dịch riêng, rồi tất cả liên kết thành **một** file `esp_master.ino.bin`.
- Không biên dịch riêng từng tab được: tab đứng một mình thiếu biến và hàm ở file khác.
- Board: `esp8266:esp8266:nodemcuv2` (NodeMCU 1.0). Nạp: `scripts\flash_boards.ps1` (xem mục 5).

## 2. Danh sách file

| File | Dòng | Mục gốc | Nội dung | Hàm chính |
|---|---|---|---|---|
| `esp_master.ino` | 297 | 1–5 | Include (U8g2, QR, ESP-NOW), `Secrets.h` (MQTT), cấu hình EMQX, chân I2C/nút, **giao thức ESP-NOW v2** (struct `SepcsEspNowStatus`, `SepcsEspNowCmd`, `SepcsSlotCompact` giống hệt ESP32), màn hình, **mọi biến trạng thái** | `calcSepcsEspNowChecksum` |
| `s06_espnow_callback.ino` | 52 | 6 | Nhận/gửi ESP-NOW: nhận gói STATUS từ ESP32, gửi ACK lệnh lên Web | `onEspNowDataRecv`, `onEspNowDataSent`, `publishSepcsQueuedAck` |
| `s07_khoi_tao_man_hinh.ino` | 226 | 7 | Gỡ kẹt bus I2C, quét địa chỉ, chẩn đoán, khởi tạo màn OLED/LCD | `recoverI2cBus`, `scanI2cPair`, `diagnoseEsp8266I2cBus`, `initI2cDisplay` |
| `s08_espnow_gui_goi.ino` | 68 | 8 | Đồng bộ kênh ESP-NOW theo kênh Wi-Fi, gửi PING, chuyển lệnh Web xuống ESP32 | `syncEspNowPeerChannel`, `sendEspNowPing`, `forwardControlCmdToSlave` |
| `s09_day_trang_thai_emqx.ino` | 264 | 9 | Đóng gói JSON trạng thái (≤ 2.998 B) đẩy lên EMQX; nhận lệnh MQTT từ Web | `publishMasterStatusToWeb`, `onMqttMessage`, `computeLiveStatusHash` |
| `s10_hien_thi_man_hinh.ino` | 346 | 10 | Vẽ màn hình: loading 0–100 %, đang kết nối, khẩn cấp, QR đỗ lệch, số xe đã đỗ, LCD1602 | `renderDisplay`, `renderOledEmergency`, `renderOledMisalignedQr`, `renderOledSimpleCount` |
| `s11_wifi_emqx.ino` | 147 | 11 | **Nối Wi-Fi** lúc khởi động (quét, hotspot ưu tiên, còn lại theo sóng mạnh) và **nối lại** Wi-Fi + EMQX khi mất | `connectWifiProfilesOnBoot`, `ensureMasterWifiAndMqtt` |
| `s12_serial_nut_bam.ino` | 76 | 12 | Lệnh Serial chẩn đoán, nút chuyển chế độ hiển thị | `handleSerialCommands`, `printDiagnosticSummary`, `handleModeButton` |
| `s13_setup_loop.ino` | 199 | 13 | **`setup()`** và **`loop()`** | `setup`, `loop` |
| `src/wifi_profiles.h` | 25 | (1) | Module Wi-Fi kiểu STM32: hằng số, `extern` 10 biến SSID/mật khẩu, khai báo hàm | `getWifiProfile`, `wifiRank` |
| `src/wifi_profiles.cpp` | 63 | (1) | Đọc `../Secrets.h`, định nghĩa 5 mạng: 0 nhà, 1 iotnhom5, 2 T3, 3 T4, **4 hotspot máy tính (ưu tiên)** | |
| `Secrets.h` | — | — | Tên/mật khẩu Wi-Fi, mật khẩu MQTT. **Không lên git.** Sinh bằng `scripts/wifi_config_tool.py` hoặc form Wi-Fi trong Control Center | |
| `libraries.txt` | — | — | Ghi chú thư viện cần cài (không được biên dịch) | |

Cột "Mục gốc" là số mục trong chú thích `// N. ...` của file cũ. Mỗi tab bắt đầu bằng đúng dòng chú thích mục đó.

## 3. Quy tắc khi sửa

1. Sửa đúng tab của chức năng: màn hình → `s07` (khởi tạo) / `s10` (vẽ), ESP-NOW → `s06`/`s08`, EMQX/JSON lên Web → `s09`, Wi-Fi → `s11`, `setup`/`loop` → `s13`.
2. **Biến toàn cục mới đặt trong `esp_master.ino`** (mục 1–5). Các tab được ghép *sau* file chính, nên biến khai báo trong một tab chỉ dùng được ở tab đó và các tab đứng sau.
3. **Struct ESP-NOW phải giống hệt ESP32** (`esp32/esp_slave/esp_slave.ino`). Test `tests/backend/firmwareProtocol.test.js` đọc cả hai sketch và báo lỗi nếu lệch.
4. Mỗi tab phải tự đóng mọi `#if … #endif` mà nó mở. Tab mới đặt tên `sNN_ten.ino` đúng thứ tự.
5. Module `.cpp/.h` trong `src/`: `.cpp` phải tự `#include <Arduino.h>`, khai báo hàm trong `.h`, biến dùng chung khai báo `extern`.
6. `src/wifi_profiles.{h,cpp}` có bản giống hệt trong `../../esp32/esp_slave/src/`. Sửa bản này thì chép sang bản kia.
7. Đổi Wi-Fi: **không sửa `Secrets.h` bằng tay**. Dùng form Wi-Fi trong Control Center hoặc `python scripts\wifi_config_tool.py apply --from-hotspot`.
8. Bộ nhớ: IRAM đang dùng ~94% (TLS tới EMQX tốn RAM). Thêm code chạy trong ngắt (`IRAM_ATTR`) cần kiểm tra lại dung lượng sau khi biên dịch.

## 4. Kiểm chứng khi tách (21/12/2026)

| Kiểm tra | Kết quả |
|---|---|
| Ghép file chính + 8 tab theo thứ tự, so với file gốc | Trùng từng byte |
| Mã do trình biên dịch ghép (bỏ dòng `#line`) | Chỉ khác 8 dòng trống ở 8 chỗ nối |
| Cân bằng `#if/#endif` từng tab | Đạt |
| Kích thước sau tách tab | IROM 389.080 B, IRAM 28.563 B, **bằng bản gốc** |
| Sau khi tách module Wi-Fi `src/` | IROM 389.048 B (−32 B), RAM không đổi; 0 cảnh báo trong code dự án |

Số liệu đầy đủ: `output/2026-12-21_20-44-52_tach_module_firmware_cong_cu_wifi/`.

## 5. Lệnh biên dịch / nạp

```powershell
$cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
& $cli --config-file "$env:USERPROFILE\.arduinoIDE\arduino-cli.yaml" compile -b esp8266:esp8266:nodemcuv2 --build-path firmware\build\esp8266 firmware\esp8266\esp_master
powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1 -Esp8266Port COM3 -Flash
```

Bản dựng nằm trong `firmware/build/esp8266/` (.gitignore, vì `.bin` chứa mật khẩu Wi-Fi).

## Broker MQTT nội bộ (từ 22/12/2026)
- `MQTT_USE_TLS 0` (đầu `esp_master.ino`): ESP8266 nối **Mosquitto trên máy tính** qua TCP 1883, không TLS (bỏ BearSSL, RAM trống tăng ~29 KB → ~36 KB).
- Địa chỉ broker: `SEPCS_SECRET_MQTT_LAN_HOST` trong `Secrets.h`; để trống = **gateway Wi-Fi** (máy tính phát hotspot `192.168.137.1`) — `resolveMqttBroker()` trong `s11_wifi_emqx.ino`.
- Mật khẩu `sepcs_device`: `SEPCS_SECRET_MQTT_PASS`, sinh/đồng bộ bằng `python scripts/mqtt_local_setup.py apply` (không in mật khẩu).
- Quay lại broker cloud có TLS: đặt `MQTT_USE_TLS 1` (host EMQX cũ còn trong code).
