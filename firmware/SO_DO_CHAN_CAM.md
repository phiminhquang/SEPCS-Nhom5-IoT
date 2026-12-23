# SEPCS — Sơ Đồ Chân Cắm & Hướng Dẫn Đấu Nối (Firmware v3)

Tài liệu đối chiếu **100%** với mã nguồn thực tế hiện tại:
- **ESP32 DevKit V1 (30 chân — Slave):** [board/esp_slave.ino](board/esp_slave.ino)
- **ESP8266 NodeMCU v2 (Master Gateway):** [esp8266/esp_master/esp_master.ino](esp8266/esp_master/esp_master.ino)
- *(Lưu ý: [demo/demo.ino](demo/demo.ino) chỉ dành cho mô phỏng Wokwi, **không** dùng sơ đồ chân đó để cắm mạch thật.)*

---

## 1. Quy tắc an toàn nguồn (Đọc trước khi cắm điện)

1. **Rút hết cáp USB và adapter ngoài** trước khi rút/cắm bất kỳ dây nào.
2. **Không nối chập `+5V` ngoài (`HCW-P715`) với `3V3` hoặc `VIN` của ESP32** khi đang cắm USB máy tính — **chỉ nối chung `GND`**.
3. **Không cấp `5V` trực tiếp vào chân GPIO ESP32** *(ngưỡng tối đa `3,3V`)*. Tất cả 5 đường tín hiệu `5V` (**4× `ECHO` HC-SR04** và **`AO` MQ-135**) bắt buộc đi qua **bộ chia áp `10 kΩ / (10 kΩ + 5,1 kΩ)`** (`5V → ~3,01V`).
4. **Chân `COM` của Relay tổng bắt buộc cắm `+3,3V` ESP32 — tuyệt đối KHÔNG cắm `+5V`**, vì 4 đầu `−` LED trụ sạc kéo trực tiếp về 4 chân PWM của ESP32 (kiểu Active-LOW).
5. **Breadboard 830 lỗ bị đứt ray nguồn ở giữa (cột 31–32):** nhớ cắm 4 dây cầu nối nếu sử dụng cả hai nửa trái/phải.
6. **Chân `D12` (`MTDI`):** bỏ trống hoàn toàn *(nếu bị kéo `HIGH` lúc boot, ESP32 tự đổi áp flash sang `1,8V` và treo)*.
7. **Chân strapping (19/12):** để trống hoàn toàn `D2`, `D5`, `D12` (board 30 chân không đưa `GPIO0` ra). Chỉ còn `D15` (DS18B20) — an toàn vì trở `4,7 kΩ` kéo lên đúng mức mặc định lúc boot. Đã gỡ trở `10 kΩ` ở `D2`.

---

## 2. Sơ đồ đấu nối theo từng thiết bị — ESP32 DevKit V1 (30 chân)

### 2.1. Phân chia ray nguồn
| Đường nguồn | Nguồn cấp | Cấp cho thiết bị nào |
|---|---|---|
| **`+5V` ngoài** | `OUT (+)` của module `HCW-P715` | 4× `HC-SR04`, `MQ-135`, `VCC` Relay tổng, `VIN` MOSFET IRF520 (quạt 5V), Servo barie `SG90`, `VCC` OLED #2 *(xem mục 2.8)* |
| **`+3,3V` ESP32** | Chân `3V3` trên ESP32 | 4× `DS18B20`, `VCC` Còi 3 chân, **`COM` tiếp điểm Relay tổng** (cấp cho 4 LED xanh lá) |
| **`GND` chung** | Nối thông `GND` `HCW-P715` ↔ `GND` ESP32 | Toàn bộ cảm biến, module, 5 bộ chia áp, breadboard to & nhỏ |

---

### 2.2. 4× Cảm biến siêu âm `HC-SR04`
*(Nhìn mặt 2 mắt tròn hướng ra trước, chân quay xuống dưới, từ trái sang phải: **`VCC` · `Trig` · `Echo` · `GND`**.)*

| Ô (trong `esp_slave.ino`) | `VCC` | `GND` | `Trig` *(cắm thẳng)* | `Echo` *(**qua bộ chia áp**)* | Ghi chú |
|---|---|---|---|---|---|
| **`A01`** | `+5V` ngoài | `GND` chung | **`D23`** (`GPIO23`) | **`D35`** (`GPIO35`) | Đã dời từ `D25 → D35`; `D35` là chân Input-only (đọc qua `GPIO_IN1_REG`) |
| **`A02`** | `+5V` ngoài | `GND` chung | **`D26`** (`GPIO26`) | **`VN`** (`GPIO39`, Input-only) | 19/12: TRIG `D5 → D26`, ECHO `D26 → VN` (né strapping); bắn luân phiên `A01→A03→A02→A04` |
| **`A03`** | `+5V` ngoài | `GND` chung | **`D18`** (`GPIO18`) | **`D34`** (`GPIO34`, Input-only) | 19/12: ECHO `D27 → D34` |
| **`A04`** | `+5V` ngoài | `GND` chung | **`D27`** (`GPIO27`) | **`D14`** (`GPIO14`) | 19/12: TRIG `D2 → D27` (né strapping, gỡ trở `10 kΩ` ở `D2`) |

---

### 2.3. 4× Đèn LED xanh lá trụ sạc (PWM độc lập `Active-LOW`, `5 kHz`)
Giữ nguyên Relay tổng cắt nguồn `+3,3V` chung; **tách riêng 4 đầu sau 4 công tắc gạt** (không nối chập chung xuống `GND`) và đưa về 4 chân PWM:

```text
+3,3V ESP32 ──► [Relay COM ── NO] ──┬── 330 Ω ──► (+) LED A01 (−) ──► Công tắc A01 ──► RX2 (GPIO16)
                                    ├── 330 Ω ──► (+) LED A02 (−) ──► Công tắc A02 ──► D19 (GPIO19)
                                    ├── 330 Ω ──► (+) LED A03 (−) ──► Công tắc A03 ──► D25 (GPIO25)
                                    └── 330 Ω ──► (+) LED A04 (−) ──► Công tắc A04 ──► TX2 (GPIO17)
```

| Ô sạc | Chân ESP32 | GPIO | Kênh LEDC | Trở hạn dòng | Mức `0%` (Tắt) | Mức `100%` (Sáng) |
|---|---|---:|---|---|---|---|
| **`A01`** | **`RX2`** | 16 | Kênh 2 (`5 kHz`, 8-bit) | `330 Ω` | `HIGH` (`3,3V`, duty `255`) | `LOW` (`0V`, duty `0`) |
| **`A02`** | **`D19`** | 19 | Kênh 3 (`5 kHz`, 8-bit) | `330 Ω` | `HIGH` (`3,3V`, duty `255`) | `LOW` (`0V`, duty `0`) |
| **`A03`** | **`D25`** | 25 | Kênh 6 (`5 kHz`, 8-bit) | `330 Ω` | `HIGH` (`3,3V`, duty `255`) | `LOW` (`0V`, duty `0`) |
| **`A04`** | **`TX2`** | 17 | Kênh 7 (`5 kHz`, 8-bit) | `330 Ω` | `HIGH` (`3,3V`, duty `255`) | `LOW` (`0V`, duty `0`) |

- **[TẠM GÁC 19/12 — cải tiến sau]** Không gắn điện trở nhỏ (330 Ω / 100 Ω) song song LED: nối tắt LED làm đèn tắt. Chỉ dùng đúng `10 kΩ` (Nâu–Đen–Đen–**Đỏ**–Nâu), đo bằng đồng hồ trước khi gắn.
- **Điện trở `10 kΩ` song song LED (cho xung mồi):** cắm `10 kΩ` (dùng `4,7–10 kΩ`, **không quá `15 kΩ`**) thẳng vào **2 chân của từng LED** trụ sạc. Khi đo, firmware bật `INPUT_PULLDOWN` (~`45 kΩ`): công tắc BẬT → chân ~`2,7V` = `HIGH`; công tắc TẮT / Relay ngắt → `0V` = `LOW`. Không cần kéo dây về Relay. *(19/12: đã gắn A01 — đọc `20/20` đúng; A02–A04 chưa gắn → firmware dùng cách dự phòng thả nổi `50 µs × 8`.)*
- **A02 đổi chân `D5 → D19` (19/12):** `D5` là chân strapping (`SPI SS`) — đo thực tế luôn `HIGH` kể cả khi bật `PULLDOWN` nên xung mồi không đọc được; `D5` chuyển sang làm `TRIG` A02 (chân xuất, không bị ảnh hưởng).
- **Dòng mỗi nhánh:** `~3,6 mA` (`(3,3V − 2,1V) / 330 Ω`), an toàn tuyệt đối cho ESP32.
- **Công tắc gạt:** Gạt **BẬT** = giả lập cắm súng sạc; gạt **TẮT** = rút súng (hở mạch, đèn tắt).
- **Bảo vệ nhiệt P3:** Ô có nhiệt độ `≥ 40 °C` tự giảm PWM còn **`50%`**. Khi **P0 cháy**, vừa hạ PWM về `0%` vừa ngắt cứng Relay `D22`.
- **Cấp sạc:** xe đỗ đúng vị trí → khóa trạng thái **5 s** để cắm súng → Camera thấy súng đã cắm mới cấp dòng & xuất PWM (ramp 10 s).
- **Mất tín hiệu Camera (> 15 s) hoặc Camera bị che (xử lý giống nhau):** ESP32 tự vận hành — siêu âm xác nhận xe **15 s** + **xung mồi** ~3 s/ô (`PULLDOWN` đọc `HIGH` 3/3 = súng đã cắm; nếu không, thả nổi `50 µs × 8`: `≥5` = cắm, `≤1` = hở, còn lại = chưa chắc → không suy ra đã cắm). Súng đã cắm 2 lần liên tiếp → cho sạc, **trần 50% PWM** (cả xe đang sạc lẫn xe mới); hở mạch 2 lần liên tiếp → ngắt PWM ô đó. Kiểm tra trước bằng lệnh `PDIAG`.

---

### 2.4. 4× Cảm biến nhiệt độ `DS18B20` (bus OneWire chung)
| Chân trên `DS18B20` | Cắm vào | Ghi chú |
|---|---|---|
| **`VCC`** (đỏ) | **`+3,3V` ESP32** | Nối song song cả 4 đầu dò |
| **`GND`** (đen) | **`GND` chung** | Nối song song cả 4 đầu dò |
| **`DATA` / `DQ`** (vàng) | **`D15`** (`GPIO15`) | Nối song song cả 4 đầu dò + **1 trở kéo lên `4,7 kΩ`** nối từ `D15` lên `+3,3V` *(bỏ qua nếu module đã có sẵn trở)* |

**Mã ROM 8 byte đã ghi nhận bằng lệnh `ROM`** *(có thể dán vào `SLOT_ROM_OVERRIDE` trong `esp_slave.ino` sau khi kiểm tra đúng vị trí từng đầu dò)*:
- `A01`: `{0x28, 0x14, 0xCC, 0x96, 0xF0, 0x01, 0x3C, 0x26}`
- `A02`: `{0x28, 0x4C, 0x5B, 0x96, 0xF0, 0x01, 0x3C, 0x4F}`
- `A03`: `{0x28, 0x06, 0x3B, 0xD7, 0x00, 0x00, 0x00, 0xDF}`
- `A04`: `{0x28, 0x69, 0x84, 0x96, 0xF0, 0x01, 0x3C, 0x23}`

---

### 2.5. Cảm biến khí gas `MQ-135`
| Chân trên `MQ-135` | Cắm vào | Ghi chú |
|---|---|---|
| **`VCC`** | **`+5V` ngoài** | Cần 1–3 phút làm nóng cuộn đốt lúc mới bật |
| **`GND`** | **`GND` chung** | — |
| **`AO`** (Analog Out) | **Qua bộ chia áp → `D36` / `VP`** (`GPIO36`) | `5V → ~3,01V` (`GAS_ADC_MAX = 3700`, báo cháy `≥ 3350`). *Đổi từ `D34` (19/12): `D34` nằm sát `ECHO A01` (`D35`), chỉnh dây khí dễ làm lỏng ECHO A01 → nay `D34` bỏ trống làm khoảng đệm* |
| **`DO`** (Digital Out) | **Bỏ trống** | Không dùng |

---

### 2.6. Module Relay tổng (1 kênh `5V`, `Active-HIGH`)
| Chân trên Relay | Cắm vào | Điện áp / Logic |
|---|---|---|
| **`VCC` / `DC+`** | **`+5V` ngoài** (`HCW-P715`) | `5V` nuôi cuộn hút (~70 mA) |
| **`GND` / `DC−`** | **`GND` chung** | `0V` |
| **`IN`** | **`D22`** (`GPIO22`) | `3,3V` logic: **`HIGH` = đóng `COM–NO`**, **`LOW` = ngắt** |
| **`COM`** *(domino)* | **`+3,3V` ESP32** | **Bắt buộc `3,3V`**, không cắm `5V` |
| **`NO`** *(domino)* | Đầu chung 4 trở `330 Ω` của 4 LED sạc | **Đóng khi có ≥ 1 xe đỗ đúng vị trí**; chỉ có xe đỗ lệch hoặc bãi trống thì ngắt; ngắt ngay khi P0/P1 |
| **`NC`** *(domino)* | **Bỏ trống** | Không dùng |

---

### 2.7. Module MOSFET `IRF520` + Quạt `5V` + 2 LED xanh dương
| Chân trên `IRF520` | Cắm vào | Ghi chú |
|---|---|---|
| **`VIN`** *(domino)* | **`+5V` ngoài** | Nguồn cho quạt |
| **`GND`** *(domino)* | **`GND` chung** | — |
| **`SIG`** *(cụm 3 chân)* | **`D4`** (`GPIO4`) | LEDC kênh 4 (`5 kHz`, 8-bit) |
| **`GND`** *(cụm 3 chân)* | **`GND` chung** | — |
| **`VCC`** *(cụm 3 chân)* | **Bỏ trống** | — |
| **`V+` / `V−`** *(domino tải)* | Quạt `5V` (+ 2 LED xanh dương qua `330 Ω`) | Chú ý đúng cực quạt *(một số quạt in ngược màu đỏ/đen)*; cực `−` quạt về **`V−`**, không cắm thẳng `GND` |

- **3 chế độ quạt mặc định:** **Tắt (`0%`, mặc định)** · **Yếu (`80%`, nhiệt `≥ 40 °C`)** · **Mạnh (`100%`, nguy hiểm P0)**.

---

### 2.8. Servo barie, Còi 3 chân & Màn hình OLED I2C #2
| Thiết bị | Chân trên thiết bị | Cắm vào | Ghi chú |
|---|---|---|---|
| **Servo `SG90` (barie)** | `VCC` (đỏ) | **`+5V` ngoài** | Không lấy `5V` từ chân `3V3` ESP32 |
| | `GND` (nâu/đen) | **`GND` chung** | — |
| | `SIG` (vàng/cam) | **`D13`** (`GPIO13`) | LEDC kênh 0 (`50 Hz`, 16-bit): `1200 µs` đóng · `950 µs` giữa · `680 µs` mở |

> **Giới hạn servo (đo thực 18/12/2026):** barie chỉ được mở **tối đa tới `680 µs`**. Xung nhỏ hơn (vd `500 µs`) kéo SG90 quá hành trình, dòng đỉnh lớn làm **sụt áp nguồn `5V` chung → OLED trên ESP32 không sáng**. Firmware đã khóa `SERVO_OPEN_US = 680` và `SERVO_MIN_SAFE_US = 680` (mọi lệnh Web/Camera/Serial đều bị chặn dưới `680 µs`).
| **Còi 3 chân (Active-LOW)** | `VCC` | **`+3,3V` ESP32** | — |
| | `GND` | **`GND` chung** | — |
| | `I/O` | **`D33`** (`GPIO33`) | **`LOW` = kêu**, **`HIGH` = tắt** |
| **OLED I2C #2** *(tường sa bàn)* | `GND` | **`GND` chung** | — |
| | `VCC` | **`+5V` ngoài** *(hoặc `+3,3V`)* | Mạch thực tế cần `5V` do sụt áp LDO `662K` trên bo OLED *(chỉ cắm `5V` nếu bo OLED ghi `3,3V–5V`)* |
| | `SDA` | **`D21`** (`GPIO21`) | I2C `100 kHz`, địa chỉ `0x3C` |
| | `SCL` | **`D32`** (`GPIO32`) | Hiển thị 4 ô `A4 A3 A2 A1` từ trái sang phải (`oledReverseSlots = true`) |

---

## 3. Sơ đồ 5 bộ chia áp `10 kΩ / (10 kΩ + 5,1 kΩ)`

Dùng cho **4 đường `ECHO` HC-SR04** (`D35, VN, D34, D14`) và **1 đường `AO` MQ-135** (`D36`/`VP`):

```text
Tín hiệu 5V (ECHO / MQ-135 AO)
      │
   [10 kΩ]
      ├────────────► Chân GPIO ESP32 (~3,01V = 5V × 15,1 / 25,1)
   [10 kΩ]
      │
  [5,1 kΩ]
      │
     GND chung
```

---

## 4. Bảng tra nhanh đủ 30 chân trên ESP32 DevKit V1

> **Tối ưu 19/12 (bỏ xung mồi, né strapping):** `MQ-135 AO` → `VP`; ECHO A02 → `VN`; ECHO A03 → `D34`; TRIG A02 → `D26`; TRIG A04 → `D27`. TRIG `D23/D26/D18/D27`, ECHO `D35/VN/D34/D14`, PWM LED `RX2/D19/D25/TX2`. Chân trống: `D2`, `D5`, `D12`.
> Board thật: **ESP32 DEVKIT V1 30 chân** (USB-C, CP2102). Hàng trái từ trên xuống: `EN · VP · VN · D34 · D35 · D32 · D33 · D25 · D26 · D27 · D14 · D12 · D13 · GND · VIN`.

> Hàng phải từ trên xuống: `D23 · D22 · TX0 · RX0 · D21 · D19 · D18 · D5 · TX2 · RX2 · D4 · D2 · D15 · GND · 3V3`.

*(Đặt ESP32 hướng cổng USB xuống dưới, đọc từ trên xuống dưới)*

| # | Hàng TRÁI | GPIO | Cắm gì / Trạng thái boot | Hàng PHẢI | GPIO | Cắm gì / Trạng thái boot | # |
|---:|---|---:|---|---|---:|---|---:|
| 1 | `EN` | — | Reset (để trống) | `D23` | 23 | `TRIG` HC-SR04 **A01** (`LOW`) | 16 |
| 2 | `VP` | 36 | `AO` MQ-135 *(qua chia áp)* | `D22` | 22 | `IN` Relay tổng (`LOW` = ngắt) | 17 |
| 3 | `VN` | 39 | `ECHO` HC-SR04 **A02** *(qua chia áp)* | `TX0` | 1 | Cổng USB Serial *(không dùng)* | 18 |
| 4 | `D34` | 34 | `ECHO` HC-SR04 **A03** *(qua chia áp)* | `RX0` | 3 | Cổng USB Serial *(không dùng)* | 19 |
| 5 | `D35` | 35 | `ECHO` HC-SR04 **A01** *(qua chia áp)* | `D21` | 21 | OLED #2 `SDA` (`INPUT_PULLUP`) | 20 |
| 6 | `D32` | 32 | OLED #2 `SCL` (`INPUT_PULLUP`) | `D19` | 19 | **PWM LED A02** (`HIGH` = tắt) | 21 |
| 7 | `D33` | 33 | Còi 3 chân `I/O` (`HIGH` = tắt) | `D18` | 18 | `TRIG` HC-SR04 **A03** (`LOW`) | 22 |
| 8 | `D25` | 25 | **PWM LED A03** (`HIGH` = tắt) | `D5` | 5 | **Bỏ trống** *(strapping, `INPUT_PULLUP`)* | 23 |
| 9 | `D26` | 26 | `TRIG` HC-SR04 **A02** (`LOW`) | `TX2` | 17 | **PWM LED A04** (`HIGH` = tắt) | 24 |
| 10 | `D27` | 27 | `TRIG` HC-SR04 **A04** (`LOW`) | `RX2` | 16 | **PWM LED A01** (`HIGH` = tắt) | 25 |
| 11 | `D14` | 14 | `ECHO` HC-SR04 **A04** *(qua chia áp)* | `D4` | 4 | `SIG` MOSFET Quạt (`LOW` = tắt) | 26 |
| 12 | `D12` | 12 | **Bỏ trống** *(`INPUT_PULLDOWN`, né `MTDI`)* | `D2` | 2 | **Bỏ trống** *(strapping, `INPUT_PULLDOWN`)* | 27 |
| 13 | `D13` | 13 | Servo barie `SIG` (`LOW` → `50 Hz`) | `D15` | 15 | Bus 4× `DS18B20` (`INPUT_PULLUP` + `4,7 kΩ`) | 28 |
| 14 | `GND` | — | **`GND` chung** | `GND` | — | **`GND` chung** | 29 |
| 15 | `VIN` | — | **Bỏ trống** khi cắm USB | `3V3` | — | **`+3,3V`** *(DS18B20, Còi, `COM` Relay)* | 30 |

---

## 5. Sơ đồ chân ESP8266 NodeMCU v2 — Master Gateway

ESP8266 tách riêng hoàn toàn (giao tiếp không dây **ESP-NOW v3** với ESP32, MAC ESP32 `68:FE:71:80:7D:C4` ↔ MAC ESP8266 `EC:FA:BC:DC:02:AE`):

| Thiết bị | Chân trên thiết bị | Chân trên NodeMCU | GPIO | Ghi chú |
|---|---|---|---|---|
| **OLED I2C #1** | `VCC` | `3V3` | — | Địa chỉ `0x3C`, xoay mặc định `180°` |
| | `GND` | `GND` | — | — |
| | `SDA` | **`D5`** | `GPIO14` | Bus I2C chính |
| | `SCL` | **`D6`** | `GPIO12` | Bus I2C chính |
| **Nút `FLASH`** *(có sẵn)* | — | `D3` | `GPIO0` | `INPUT_PULLUP` (Active-LOW) |
| **LED onboard** *(có sẵn)* | — | `D4` | `GPIO2` | Active-LOW |
| **Chân trống dự phòng** | — | `D1, D2, D7, D8` | `5, 4, 13, 15` | Có thể xuất PWM phần mềm *(lưu ý `D8` phải `LOW` lúc boot)* |

---

## 6. Lệnh Serial Monitor kiểm tra nhanh (ESP32, `115200 baud`)

| Lệnh | Tác dụng |
|---|---|
| `DIAG` | Quét ma trận `4×4` `TRIG × ECHO` của `HC-SR04` + đo `MQ-135` |
| `ROM` | In 4 mã ROM 8 byte của `DS18B20` đang gắn trên `D15` |
| `I2C` | Kiểm tra kéo lên & quét địa chỉ OLED (`D21/D32`, `0x3C`) |
| `PDIAG` | Xung mồi 4 kênh khi Relay đóng/ngắt → `MẠCH KÍN` / `HỞ MẠCH` / `CHƯA CHẮC` (cảnh báo nếu Relay ngắt vẫn kín) |
| `TRIGSCAN` | Dò chân dây HC-SR04: bắn TRIG trên D26/D27/D5/D2/D25/D19/D18/D23, nghe ECHO trên 11 chân → in `TRIG Dx -> Dy=..cm` |
| `PSCAN` | Đo chi tiết xung mồi: số lần `HIGH`/20 ở thả nổi `50 µs…20 ms`, `PULLDOWN`, `PULLUP`, Relay đóng/ngắt |
| `PINCHECK` | Đo sâu 6 chân `D35, D2, D16, D5, D25, D17` (`mV`, xung `µs`, ngắn mạch, 5 lượt Relay) |
| `P1 0..100` / `P1 BREATH` / `PAUTO` | Thử mức sáng LED `A01` (tương tự `P2..P4`), nhấp nháy mượt, hoặc trả tự động |
| `F0` / `F80` / `F100` / `FAUTO` | Thử quạt (`0% / 80% / 100%`) hoặc trả tự động *(thêm `!` như `F0!` để tạm bỏ sàn P3)* |
| `R` / `RELAY_ON` / `RELAY_OFF` / `RELAY_AUTO` | Đóng thử 5 giây / bật tay / tắt tay (giữ PWM từng ô) / về tự động — không kích P0 |
| `O` / `C` / `1` / `2` / `3` | Mở (`680 µs`), đóng (`1200 µs`), hoặc preset barie (`950 / 1200 / 680 µs`) |
| `NOW` | Kiểm tra trạng thái ghép cặp `ESP-NOW v3` với ESP8266 |
| `REVBOX` / `FLIP` / `MIRROR` | Đảo thứ tự khung `A1–A4` ↔ `A4–A1` / xoay `180°` / gương ngang trên OLED |
