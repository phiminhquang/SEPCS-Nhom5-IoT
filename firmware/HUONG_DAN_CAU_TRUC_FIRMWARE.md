# Hướng dẫn cấu trúc và sửa firmware ESP32 / ESP8266 (21/12/2026)

## 1. Ý tưởng

Giống dự án STM32 (`main.c` + nhiều `.c/.h`), mỗi sketch Arduino là **một thư mục**. Khi biên dịch, mọi file trong thư mục được **gộp và liên kết thành một firmware duy nhất** (`.bin`), rồi nạp lên board một lần.

Có hai loại file module:

| Loại | Đặt ở đâu | Cách Arduino xử lý | Dùng khi |
|---|---|---|---|
| `.ino` phụ (tab) | Thư mục gốc của sketch | **Ghép nối** vào sau file `.ino` chính theo thứ tự chữ cái, tự sinh khai báo hàm | Chia nhỏ file dài mà không phải sửa code |
| `.cpp` + `.h` | Thư mục con `src/` (biên dịch đệ quy) | Dịch riêng như C/C++ thường, rồi liên kết | Module độc lập, kiểu STM32: có `extern`, khai báo hàm trong `.h` |

Thư mục con khác `src/` **không** được biên dịch.

## 2. Cấu trúc hiện tại

### ESP32 Slave — `firmware/esp32/esp_slave/`
```
firmware/esp32/esp_slave/
├── esp_slave.ino                  ← mục 1–6: include, cấu hình, chân, ngưỡng, biến toàn cục
├── s07_co_cau_chap_hanh.ino       ← 7. relay, PWM, servo barie
├── s08_uu_tien_p0_p5.ino          ← 8. xử lý ưu tiên P0→P5
├── s08b_oled.ino                  ← 8B. màn OLED 128x64
├── s09_bo_dem_json_trang_thai.ino ← 9. bộ đệm an toàn 15 s, đóng gói JSON
├── s10_supabase.ino               ← 10. Supabase REST
├── s11_mqtt_lan_udp.ino           ← 11. UDP LAN với Camera AI (+ code EMQX trực tiếp từ ESP32: tắt, `ENABLE_EMQX_MQTT 0`, ESP8266 đảm nhiệm EMQX)
├── s11b_espnow.ino                ← 11B. ESP-NOW với ESP8266
├── s12_ds18b20_serial.ino         ← 12. DS18B20 + lệnh Serial Monitor
├── s12b_sieu_am_ngat.ino          ← 12B. ngắt IRAM, siêu âm HC-SR04
├── s13_chu_ky_quet.ino            ← 13. chu kỳ quét hệ thống
├── s14_setup_loop.ino             ← 14. setup() và loop()
├── CommandProtocol.h              ← định dạng lệnh
├── Secrets.h                      ← mật khẩu (KHÔNG lên git)
└── src/
    ├── wifi_profiles.h            ← khai báo: 5 mạng, getWifiProfile(), wifiRank()
    └── wifi_profiles.cpp          ← định nghĩa, đọc ../Secrets.h
```

### ESP8266 Master — `firmware/esp8266/esp_master/`
```
firmware/esp8266/esp_master/
├── esp_master.ino                 ← mục 1–5: include, cấu hình, EMQX, ESP-NOW, trạng thái
├── s06_espnow_callback.ino        ← 6. callback ESP-NOW
├── s07_khoi_tao_man_hinh.ino      ← 7. quét và khởi tạo màn I2C
├── s08_espnow_gui_goi.ino         ← 8. đổi kênh, gửi PING/CMD
├── s09_day_trang_thai_emqx.ino    ← 9. đóng gói, đẩy trạng thái lên EMQX
├── s10_hien_thi_man_hinh.ino      ← 10. vẽ màn hình
├── s11_wifi_emqx.ino              ← 11. nối Wi-Fi + EMQX
├── s12_serial_nut_bam.ino         ← 12. Serial + nút bấm
├── s13_setup_loop.ino             ← 13. setup() và loop()
├── Secrets.h
└── src/wifi_profiles.{h,cpp}      ← cùng module Wi-Fi với ESP32
```

## 3. Đã kiểm chứng việc tách không đổi chức năng

| Kiểm tra | ESP32 | ESP8266 |
|---|---|---|
| Ghép các tab lại = file gốc (so từng byte) | Trùng | Trùng |
| Mã do trình biên dịch ghép (bỏ dòng `#line`) so với bản gốc | Chỉ khác 11 dòng trống ở chỗ nối | Chỉ khác 8 dòng trống |
| Mỗi tab cân bằng `#if … #endif` | Đạt | Đạt |
| Kích thước sau khi tách tab | 1.171.279 B (= bản gốc) | IROM 389.080 B (= bản gốc) |
| Sau khi tách module Wi-Fi `src/` | 1.171.319 B (+40 B), RAM không đổi | IROM 389.048 B (−32 B), RAM không đổi |

## 4. Quy tắc khi sửa

**Sửa trong tab `.ino`:**
1. Sửa đúng tab của mục đó, ví dụ barie thì sửa `s07_co_cau_chap_hanh.ino`.
2. Biến toàn cục mới đặt ở **file `.ino` chính** (mục 6), vì các tab được ghép *sau* file chính. Đặt trong tab thì chỉ tab đó và các tab đứng sau nó dùng được.
3. Mỗi tab phải tự đóng mọi `#if` mà nó mở.
4. Tên tab giữ tiền tố `sNN_`: Arduino ghép theo thứ tự chữ cái, tiền tố này giữ đúng thứ tự mục.

**Tạo module `.cpp/.h` mới trong `src/`, kiểu STM32:**
1. `src/ten_module.h`: `#pragma once`, `#include <Arduino.h>`, khai báo hàm, `extern` cho biến dùng chung.
2. `src/ten_module.cpp`: `#include "ten_module.h"`, định nghĩa biến và hàm. Biến chỉ được định nghĩa ở **một** `.cpp`.
3. Trong `.ino` chính: `#include "src/ten_module.h"`.
4. File `.cpp` **không** được tự sinh khai báo hàm như `.ino`: hàm nào gọi trước khi định nghĩa thì phải khai báo trong `.h`.
5. `.cpp` không thấy biến khai báo trong `.ino`. Biến cần dùng chung thì chuyển vào module, hoặc khai báo `extern` trong `.h` và định nghĩa trong `.ino`.

Module Wi-Fi là mẫu tham khảo: [board/src/wifi_profiles.h](board/src/wifi_profiles.h), [board/src/wifi_profiles.cpp](board/src/wifi_profiles.cpp). Hai board giữ **hai bản giống nhau** vì Arduino chỉ biên dịch file trong thư mục sketch. Sửa một bản thì chép sang bản kia.

## 5. Biên dịch và nạp

```powershell
$cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$cfg = "$env:USERPROFILE\.arduinoIDE\arduino-cli.yaml"
& $cli --config-file $cfg compile -b esp32:esp32:esp32 --build-path firmware\build\esp32 firmware\esp32\esp_slave
& $cli --config-file $cfg compile -b esp8266:esp8266:nodemcuv2 --build-path firmware\build\esp8266 firmware\esp8266\esp_master
```

- Bản dựng nằm trong `firmware/build/` (đã .gitignore, vì `.bin` chứa mật khẩu Wi-Fi).
- Nạp: `powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1 -Esp32Port COM5 -Esp8266Port COM3 -Flash`. Script kiểm tra bản dựng mới hơn mã nguồn (kể cả `src/`) trước khi nạp.
- Arduino IDE vẫn mở được bình thường: mở `esp_slave.ino`, các tab `sNN_…` hiện thành tab riêng.

## 6. Đổi Wi-Fi

Không sửa `Secrets.h` bằng tay. Dùng công cụ:

```powershell
python scripts\wifi_config_tool.py init                  # lần đầu: tạo firmware\wifi_profiles.local.json
python scripts\wifi_config_tool.py apply --from-hotspot  # lấy tên + mật khẩu hotspot Windows hiện tại
python scripts\wifi_config_tool.py check                 # 2 board, hotspot, bản dựng có khớp không
python scripts\wifi_config_tool.py report --out <thư mục> # xuất cấu hình (không mật khẩu)
```

Sửa mạng khác (nhà, trường): sửa `firmware\wifi_profiles.local.json`, chạy `apply`, rồi biên dịch và nạp lại.

| Thành phần | Cần cấu hình Wi-Fi? |
|---|---|
| ESP32, ESP8266 | **Có**: 5 mạng ghi vào firmware |
| Camera EZVIZ | Cài bằng app EZVIZ (chế độ AP). Camera AI chỉ lưu IP theo chế độ Hotspot/Nhà/Trường |
| Hub | **Không**: chỉ dùng IP ESP32 do Camera AI và gói báo hiệu báo lên |
| Web | **Không**: chạy trên máy tính, nói chuyện với Hub/EMQX/Supabase |
