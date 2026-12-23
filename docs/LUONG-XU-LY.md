# Luồng xử lý SEPCS

Sơ đồ vẽ bằng Mermaid; xem được trong VS Code (Markdown Preview), GitHub hoặc Obsidian. Cập nhật ngày 20/12/2026.

## 1. Luồng chính của cả dự án

```mermaid
flowchart LR
    subgraph SA["Sa bàn (phần cứng)"]
        US["4× HC-SR04<br/>siêu âm"] --> E32
        DS["4× DS18B20<br/>nhiệt độ"] --> E32
        MQ["MQ-135<br/>khí gas"] --> E32
        E32["ESP32 Slave<br/>quyết định an toàn P0→P5"] --> ACT["Relay D22 · 4 PWM sạc<br/>Barie D13 · Quạt D4 · Còi D33 · OLED"]
        E32 <-- "ESP-NOW" --> E82["ESP8266 Master<br/>OLED + cầu MQTT"]
    end
    CAM["Camera EZVIZ<br/>RTSP 1080p"] --> CV["Camera Vision (Python)<br/>xe · độ lệch · Port · EVGun · barie"]
    CV <-- "UDP LAN 18892<br/>(bản tin rút gọn ≤ 1 400 B)" --> E32
    CV -- "HTTP" --> HUB["Python Hub :18891<br/>gộp dữ liệu, lưu Supabase"]
    E32 -- "UDP LAN" --> HUB
    E32 <-- "MQTT TLS 8883<br/>(bản tin đầy đủ, lệnh, ACK)" --> EMQX["EMQX Cloud"]
    E82 <--> EMQX
    EMQX <--> WEB["Web Node :3001<br/>React + Express"]
    HUB --> SB[("Supabase<br/>PostgreSQL + Auth")]
    WEB <--> SB
    USER["Người dùng / Admin<br/>(PC, điện thoại, QR)"] <--> WEB
    L["Launcher<br/>SEPCS Control Center"] -. "bật / tắt / theo dõi" .-> CV & HUB & WEB & E32
```

Nguyên tắc: **ESP32 là nơi quyết định an toàn cuối cùng.** Camera và Web chỉ gửi gợi ý hoặc lệnh. Khi mất Camera, ESP32 tự vận hành bằng siêu âm và giới hạn sạc tối đa 50%.

## 2. Firmware ESP32 (vòng lặp chính)

```mermaid
flowchart TD
    A["Đọc siêu âm 4 ô<br/>(ngắt cứng, lọc median + Kalman)"] --> B["Đọc DS18B20 4 ô + MQ-135<br/>(8 mẫu, trung vị 5, phát hiện rời dây)"]
    B --> C["Nhận bản tin Camera qua UDP<br/>(có xe, độ lệch, đã cắm, bị che)"]
    C --> D{"Xác nhận có xe<br/>siêu âm ≤ 22 cm ≥ 15 s<br/>hoặc Camera + siêu âm ≥ 3 s<br/>hoặc Camera + mất tiếng vọng"}
    D --> E{"Đánh giá ưu tiên"}
    E -- "≥ 60 °C / RoR ≥ 0,5 °C/s / khí ≥ 90% giữ 1,5 s" --> P0["P0 PCCC: ngắt relay + 4 PWM,<br/>mở barie, quạt 100%, còi"]
    E -- "lỗi cảm biến ô" --> P1["P1 khóa ô lỗi"]
    E -- "xe lệch / chưa cắm" --> P2["P2 chờ duyệt sạc"]
    E -- "≥ 40 °C / khí ≥ 40%" --> P3["P3 quạt 80%, giảm PWM ô nóng 50%"]
    E -- "lệnh Web / Serial" --> P4["P4 lệnh thủ công"]
    E -- "bình thường" --> P5["P5 sạc theo mức pin<br/>(pin ngẫu nhiên khi cắm, giảm dần gần đầy)"]
    P0 & P1 & P2 & P3 & P4 & P5 --> F["Xuất PWM, relay, servo, quạt, còi"]
    F --> G["Gửi trạng thái:<br/>UDP rút gọn → Camera/Hub · MQTT đầy đủ → Web · ESP-NOW → ESP8266"]
    G --> H["Vẽ OLED: số ô trống, TB nhiệt độ, khí, quạt"]
    H --> A
```

## 3. Camera Vision

```mermaid
flowchart TD
    R["Khung RTSP 1080p"] --> S{"Thấy sa bàn?"}
    S -- "không (bị che)" --> OC["Báo bị che → ESP32 giới hạn 50%"]
    S -- "có" --> ROI["ROI pipeline: chỉ xử lý ô có chuyển động<br/>(đường nhanh) hoặc toàn khung (đường đầy đủ)"]
    ROI --> CAR["Nhận diện xe theo ô<br/>độ bao ≥ 85% · góc &lt; 30°"]
    CAR --> STAB["Bộ ổn định trạng thái<br/>(chống nháy)"]
    STAB --> PP["Port → EVGun (4 lần/s)<br/>bắn tia cùng hàng · suy từ độ dài khối đen"]
    PP --> TRK["Bỏ phiếu 3/5 · giữ chạm 1,5 s → ĐÃ CẮM<br/>chỉ nhả khi thấy rút ≥ 3 s, không nhả khi còn PWM"]
    TRK --> OUT["Kết quả mỗi ô: có xe, độ lệch, cable_state"]
    OUT --> U["UDP → ESP32"] & H["HTTP → Hub"] & O["OSD: khung ô, xe, Port (tím),<br/>EVGun (vàng), ĐÃ CẮM (xanh lá)"]
    R --> BAR["Nhận diện xe vào / ra ở barie"] --> U
```

Từ 20/12, **cả hai đường** (nhanh và đầy đủ) đều lấy trạng thái cắm từ bộ Port/EVGun. Lớp phủ của bộ dò dây cũ không còn được vẽ.

## 4. Web (Node + React)

```mermaid
flowchart LR
    U["Trình duyệt"] -- "HTTPS / HTTP LAN" --> API["Express API<br/>helmet · CORS · rate limit · Joi"]
    API --> AUTH["Xác thực JWT HS256<br/>+ giải mã AES-256-GCM"]
    AUTH --> CTRL["Controller → Service → Model"]
    CTRL -- "RPC / bảng (RLS)" --> SB[("Supabase")]
    CTRL -- "lệnh (commandId, bootId, seq)" --> MQ["MQTT → ESP32"]
    MQ -- "status / ack / lwt" --> ST["deviceState"] --> SSE["Đẩy trạng thái tới giao diện"]
    MQ -- "ack" --> REC["reconciliation → lưu ACK<br/>(RECONCILE_ENABLED)"] --> SB
```

## 5. Python Hub

```mermaid
flowchart LR
    E["UDP ESP32<br/>(giải mã bản tin c:1,<br/>giữ trường từ MQTT)"] --> F["Bản tin gộp<br/>/api/fused-state"]
    M["MQTT EMQX status"] --> F
    C["HTTP Camera"] --> F
    F --> T["Lưu telemetry_logs<br/>mỗi 15 s"] --> SB[("Supabase")]
    F --> SESS["Mở / đóng phiên sạc<br/>(xe rời ô ≥ 5 s)"] --> SB
    F --> AL["Cảnh báo admin khi có sự cố<br/>ảnh đỗ lệch khi người dùng bấm sạc"]
    F --> HL["/api/hub/health → Launcher"]
```

## 6. Launcher (trạng thái từng thành phần)

```mermaid
stateDiagram-v2
    [*] --> DA_TAT
    DA_TAT --> KHOI_TAO: bật tiến trình
    KHOI_TAO --> DANG_KET_NOI: trả lời health, chưa có liên kết
    KHOI_TAO --> MAT_KET_NOI: quá 25 s không trả lời
    DANG_KET_NOI --> DANG_CHAY: liên kết thông (MQTT / EMQX / dữ liệu Camera / ESP8266)
    DANG_CHAY --> DANG_KET_NOI: mất liên kết &lt; 20 s
    DANG_KET_NOI --> MAT_KET_NOI: mất liên kết ≥ 20 s (đã từng chạy)
    DANG_CHAY --> MAT_KET_NOI: tiến trình chết / không trả lời
    MAT_KET_NOI --> KHOI_TAO: watchdog tự bật lại
    DANG_CHAY --> DA_TAT: người dùng bấm Tắt / Dừng tất cả
```

Hàm `component_state()` / `overall_state()` trong `launcher/sepcs_launcher.py`; test ở `tests/python/test_launcher_status.py`.
