# Firmware ESP32 Slave (`esp_slave`): cấu trúc module

Ngày 21/12/2026, `board.ino` (5.556 dòng) được chia thành **nhiều file theo mục** và chuyển về `firmware/esp32/esp_slave/`, file chính đổi tên thành `esp_slave.ino`. Cách chia giống `main.c` + các `.c/.h` của STM32. Chức năng **không đổi**: mã ghép lại trùng từng byte với bản gốc, kích thước firmware bằng bản gốc (xem mục 4).

Hướng dẫn chung cho cả hai board: [../../HUONG_DAN_CAU_TRUC_FIRMWARE.md](../../HUONG_DAN_CAU_TRUC_FIRMWARE.md). Firmware ESP8266: [../../esp8266/esp_master/README.md](../../esp8266/esp_master/README.md).

## 1. Biên dịch thế nào

- **Chỉ mở và biên dịch `esp_slave.ino`.** Arduino tự biên dịch **cả thư mục** `esp_slave/`: các tab `sNN_*.ino` được ghép vào sau `esp_slave.ino` theo thứ tự tên, `src/*.cpp` được dịch riêng, rồi tất cả liên kết thành **một** file `esp_slave.ino.bin`.
- Không biên dịch riêng từng tab được: tab đứng một mình thiếu biến và hàm ở file khác.
- Board: `esp32:esp32:esp32` (ESP32 Dev Module). Nạp: `scripts\flash_boards.ps1` (xem mục 5).

## 2. Danh sách file

| File | Dòng | Mục gốc | Nội dung | Hàm chính |
|---|---|---|---|---|
| `esp_slave.ino` | 466 | 1–6 | Include, `Secrets.h` (MQTT/Supabase), cấu hình EMQX/LAN/ESP-NOW/Supabase, **chân phần cứng**, ngưỡng PCCC/MQ-2, **mọi biến toàn cục và trạng thái** | `ensureSepcsIdentity` |
| `s07_co_cau_chap_hanh.ino` | 532 | 7 | Cơ cấu chấp hành: còi, servo barie, PWM sạc, quạt; mô phỏng SoC; điều kiện cho phép sạc từng ô | `serviceBarrierServo`, `setChargerPower`, `writeFanPwm`, `advanceSlotCharging`, `evaluateSlotApprovals`, `isSlotLocked`, `serviceStopReasonTracking` |
| `s08_uu_tien_p0_p5.ino` | 238 | 8 | Bộ xử lý ưu tiên P0→P5, xuất ra relay/PWM/còi/barie | `applyOutputs` |
| `s08b_oled.ino` | 505 | 8B | Màn OLED 128x64 I2C (SSD1306/SH1106): khởi tạo, chẩn đoán bus, màn khởi động, QR đỗ lệch, trạng thái | `initOledDisplay`, `showOledBootSplash`, `renderOledStatus`, `renderOledMisalignedQr` |
| `s09_bo_dem_json_trang_thai.ino` | 330 | 9 | Bộ đệm an toàn 15 s, đóng gói JSON trạng thái (UDP gọn `"c":1` và JSON đầy đủ) | `buildUdpStatusJson`, `buildStatusJson`, `updateResetSafetyTimer` |
| `s10_supabase.ino` | 73 | 10 | Gửi lịch sử lên Supabase REST | `pushTelemetryToSupabase`, `pushSafetyEventToSupabase` |
| `s11_mqtt_lan_udp.ino` | 58 | 11 | Gửi bản tin UDP lớn, đẩy trạng thái/sự kiện tới Camera AI trong LAN | `sendUdpLarge`, `sendLanStatusTo`, `pushLanEventToPeers` |
| `s11b_espnow.ino` | 1.028 | 11B | **ESP-NOW với ESP8266** (gói STATUS, lệnh, checksum). Theo đúng thứ tự file gốc, tab này **còn chứa**: phân tích và thực thi lệnh JSON (`applyControlJson`), lắng nghe UDP 18892 + phát gói báo hiệu 18893, nối lại Wi-Fi, MQTT trực tiếp từ ESP32 (tắt bằng `ENABLE_EMQX_MQTT 0` vì ESP8266 Master đảm nhiệm EMQX) | `initEspNowDisplayBridge`, `sendEspNowDisplayStatus`, `onEspNowDataRecv`, `applyControlJson`, `handleLanUdpPackets`, `broadcastEspEdgeBeacon`, `ensureWifiConnected` |
| `s12_ds18b20_serial.ino` | 633 | 12 | Quét ROM DS18B20, **lệnh Serial Monitor** (TN2…), đọc khí MQ-2 (trung vị 5 lần, báo chập chờn khi dao động > 700 ADC) | `printMappedDs18b20Roms`, `handleSerialInput`, `updateGasFiltered` |
| `s12b_sieu_am_ngat.ino` | 689 | 12B | Ngắt `IRAM_ATTR` đọc siêu âm HC-SR04 luân phiên 4 kênh, lọc 3 tầng; hiệu chuẩn siêu âm và nhiệt (lưu NVS); **log P0** (`P0TRIP/P0SNAP/P0CLEAR`) | `handleEchoEdgeISR`, `measureAllUltrasonicFiltered3Stage`, `handleUltraCalCommand`, `handleTempCalCommand`, `logP0TripIfNew` |
| `s13_chu_ky_quet.ino` | 476 | 13 | Chu kỳ quét hệ thống: đọc cảm biến, đánh giá an toàn, cập nhật trạng thái | `runSystemCycle` |
| `s14_setup_loop.ino` | 476 | 14 | **`setup()`** (khởi tạo, chọn Wi-Fi theo sóng, hotspot ưu tiên) và **`loop()`**; dốc PWM sạc, dò tải sạc khi không có camera | `setup`, `loop`, `serviceChargingRamp`, `serviceNoCamLoadProbe` |
| `src/wifi_profiles.h` | 25 | (1) | Module Wi-Fi kiểu STM32: hằng số, `extern` 10 biến SSID/mật khẩu, khai báo hàm | `getWifiProfile`, `wifiRank` |
| `src/wifi_profiles.cpp` | 63 | (1) | Đọc `../Secrets.h`, định nghĩa 5 mạng: 0 nhà, 1 iotnhom5, 2 T3, 3 T4, **4 hotspot máy tính (ưu tiên)** | |
| `CommandProtocol.h` | 27 | — | Định dạng lệnh dùng chung | |
| `Secrets.h` | — | — | Tên/mật khẩu Wi-Fi, MQTT, Supabase. **Không lên git.** Sinh bằng `scripts/wifi_config_tool.py` | |
| `libraries.txt` | — | — | Ghi chú thư viện cần cài (không được biên dịch) | |

Cột "Mục gốc" là số mục trong chú thích `// N. ...` của `board.ino` cũ. Mỗi tab bắt đầu bằng đúng dòng chú thích mục đó.

## 3. Quy tắc khi sửa

1. Sửa đúng tab của chức năng: barie/PWM → `s07`, OLED → `s08b`, ESP-NOW/lệnh/UDP → `s11b`, siêu âm/hiệu chuẩn → `s12b`, `setup`/`loop` → `s14`.
2. **Biến toàn cục mới đặt trong `esp_slave.ino`** (mục 6). Các tab được ghép *sau* `esp_slave.ino`, nên biến khai báo trong một tab chỉ dùng được ở tab đó và các tab đứng sau.
3. Mỗi tab phải tự đóng mọi `#if … #endif` mà nó mở.
4. Thêm tab mới: đặt tên `sNN_ten.ino` đúng thứ tự (Arduino ghép theo thứ tự chữ cái: `s08_` đứng trước `s08b_`).
5. Module tách hẳn (`.cpp/.h`) đặt trong `src/`: `.cpp` phải tự `#include <Arduino.h>`, khai báo hàm trong `.h`, biến dùng chung khai báo `extern`. Xem mẫu `src/wifi_profiles.*`.
6. `src/wifi_profiles.{h,cpp}` có bản giống hệt trong `../../esp8266/esp_master/src/`. Sửa bản này thì chép sang bản kia.
7. Đổi Wi-Fi: **không sửa `Secrets.h` bằng tay**. Dùng `python scripts\wifi_config_tool.py apply --from-hotspot` (hoặc sửa `firmware\wifi_profiles.local.json` rồi `apply`). Launcher tự làm việc này khi hotspot Windows đổi.

## 4. Kiểm chứng khi tách (21/12/2026)

| Kiểm tra | Kết quả |
|---|---|
| Ghép `esp_slave.ino` + 11 tab theo thứ tự, so với file gốc | Trùng từng byte |
| Mã do trình biên dịch ghép (bỏ dòng `#line`) | Chỉ khác 11 dòng trống ở 11 chỗ nối |
| Cân bằng `#if/#endif` từng tab | Đạt |
| Kích thước sau tách tab | Flash 1.171.279 B, RAM 54.508 B, **bằng bản gốc** |
| Sau khi tách module Wi-Fi `src/` | Flash 1.171.319 B (89%, +40 B), RAM không đổi; 0 cảnh báo trong code dự án |

Số liệu đầy đủ: `output/2026-12-21_20-44-52_tach_module_firmware_cong_cu_wifi/`.

## 5. Lệnh biên dịch / nạp

```powershell
$cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
& $cli --config-file "$env:USERPROFILE\.arduinoIDE\arduino-cli.yaml" compile -b esp32:esp32:esp32 --build-path firmware\build\esp32 firmware\esp32\esp_slave
powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1 -Esp32Port COM5 -Flash
```

Bản dựng nằm trong `firmware/build/esp32/` (.gitignore, vì `.bin` chứa mật khẩu Wi-Fi).
