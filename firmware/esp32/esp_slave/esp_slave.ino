/**
 * =========================================================================================
 * SEPCS — BAN NAP MACH ESP32 THUC TE (firmware/esp32/esp_slave/esp_slave.ino)
 * HE THONG BAI XE & TRAM SAC THONG MINH CHUAN PCCC EV (P0 -> P5) — EMQX CLOUD + SUPABASE
 * =========================================================================================
 * Thiet ke khop 100% voi so do ban giao sa ban thuc te (docs/BAN-GIAO-SO-DO-MACH-ESP32.html):
 *   - Wi-Fi  : Doi WIFI_SSID / WIFI_PASS o Muc 1 sang Wi-Fi thuc te cua phong/diem trinh chieu
 *   - HC-SR04: 4 cam bien co dinh, 4 chan TRIG rieng biet {D23, D26, D18, D27} ban luan phien xen ke (0 nhieu cheo!)
 *              ECHO qua bo chia ap 10k / (10k + 5.1k): D35 (A01), D26 (A02), D27 (A03), D14 (A04) + ngat cung IRAM_ATTR
 *   - DS18B20: 4 cam bien 3 chan gom chung D15 (VCC 3V3, GND chung, tro keo len 4.7k)
 *              Tu dong in ROM 8 byte cua 4 dau do len Serial luc khoi dong; ho tro gan co dinh bang SLOT_ROM_OVERRIDE
 *   - MQ-2   : AO qua (thay MQ-135 tu 22/12) bo chia ap 10k / (10k + 5.1k) -> D36/VP (doi tu D34 19/12: tach xa ECHO A01 D35) (5V * 0.6016 = 3.01V ~ 3700 ADC, lay trung binh 4 mau)
 *   - Relay  : IN -> D22 (Active-HIGH: HIGH dong COM-NO, LOW ngat).
 *              4 nhanh LED sac xanh la noi song song tu NO Relay -> 330 Ohm -> LED -> Cong tac gat -> GND
 *              (Khong dung PWM rieng tren D5/D18/D19/D21 -> giu trong D21 cho OLED SH1106)
 *   - Quat   : SIG -> D4 (MOS Module IRF520 dieu khien quat 5V + 2 LED xanh duong, co kick-start 150ms tu 0%->25%)
 *   - Barie  : Servo day vang -> D13, gan dao chieu tren sa ban (LEDC 50Hz 16-bit Kenh 0, khong dung ESP32Servo):
 *              1200 us = DONG (nam ngang), 950 us = GIUA, 680 us = MO an toan (xoay mem 25us/18ms + tu nha PWM sau 450ms!)
 *   - Coi    : Coi 3 chan VCC=3V3, I/O -> D33 (Active-LOW: LOW keu, HIGH tat)
 *   - OLED   : Man hinh OLED 1.3" 128x64 SH1106 I2C 100kHz (VCC=3V3, GND=GND, SCL=D32, SDA=D21) — DA BAT SAN (ENABLE_OLED_SH1106 = 1)
 *              Hien thi 4 o A1..A4, muc uu tien P0..P5, Nhiet/Gas/Quat, Relay/Barie, trang thai Camera/LAN & canh bao PCCC!
 *
 * Luu y: De chay mo phong tren Wokwi, su dung ban firmware/demo/demo.ino.
 *
 * Thu vien can cai trong Arduino IDE Library Manager (firmware/esp32/esp_slave/libraries.txt):
 *   - PubSubClient       (by Nick O'Leary)
 *   - OneWire
 *   - DallasTemperature
 *   - U8g2               (bat buoc cho man hinh OLED 1.3" SH1106 — cai trong Arduino Library Manager)
 */

#include <Arduino.h>
#include <esp_system.h>
#include <esp_random.h>
#include <stdlib.h>
#include "CommandProtocol.h"
#include <esp_timer.h>
#include "soc/gpio_reg.h"
#include <WiFi.h>
#include <WiFiUdp.h>
#include <lwip/sockets.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <PubSubClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <qrcode.h>
#include <Preferences.h>

SepcsCommandProtocol sepcsCommands;
uint32_t sepcsDeviceSeq = 0;
const char* sepcsHighestText() { static char text[24]; snprintf(text,sizeof(text),"%llu",(unsigned long long)sepcsCommands.highest); return text; }
void ensureSepcsIdentity() {
    if (sepcsCommands.boot[0]) return;
    snprintf(sepcsCommands.boot, sizeof(sepcsCommands.boot), "%08lx%08lx%08lx%08lx",
        (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random());
}

#if defined(__has_include)
#if __has_include("Secrets.h")
#include "Secrets.h"
#endif
#endif
#ifndef SEPCS_SECRET_MQTT_PASS
#define SEPCS_SECRET_MQTT_PASS ""
#endif
#ifndef SEPCS_SECRET_SUPABASE_API_KEY
#define SEPCS_SECRET_SUPABASE_API_KEY ""
#endif

// 1. CAU HINH WI-FI THUC TE (3 MANG TU DONG CHUYEN)
#include "src/wifi_profiles.h"   // 21/12: danh sach Wi-Fi tach thanh module src/wifi_profiles.{h,cpp}
uint8_t     activeWifiSlot    = 0; // 0 = Nha 2.4GHz, 1 = , 2 =

// 2. CAU HINH EMQX CLOUD (DA GIAO CHO ESP8266 MASTER COM4 DAM NHIEM!)
#define ENABLE_EMQX_MQTT        0      // 0 = ESP32 la SLAVE, khong gui truc tiep Web -> ESP8266 Master (COM4) dam nhiem EMQX/Web!
const char*    MQTT_HOST      = "m116b616.ala.asia-southeast1.emqxsl.com";
const uint16_t MQTT_PORT      = 8883;
const char*    MQTT_USER      = "sepcs_device";
const char*    MQTT_PASS      = SEPCS_SECRET_MQTT_PASS;
const char*    MQTT_PREFIX    = "sepcs/v1/lot1";

// 2B. DONG BO TRUC TIEP LAN UDP (CAMERA_VISION <-> ESP32 SLAVE TAI BIEN)
#define ENABLE_LAN_EDGE_SYNC    1      // 1 = Chu dong bat tay truc tiep Camera_Vision <-> ESP32 Slave qua Wi-Fi LAN (~3-15ms)
constexpr uint16_t LAN_UDP_PORT            = 18892; // Cong ESP32 lang nghe SEPCS_EDGE_HELLO / SEPCS_EDGE_SYNC
constexpr uint16_t CAM_DISCOVERY_PORT      = 18893; // Cong ESP32 phat beacon chu dong tim Camera_Vision trong cung Wi-Fi
constexpr uint32_t EDGE_BEACON_INTERVAL_MS = 3000UL;
constexpr uint32_t EDGE_PEER_TIMEOUT_MS    = 12000UL;

// 2C. DONG BO 2 CHIEU ESP-NOW VOI ESP8266 MASTER (COM4 -> WEB + MAN HINH I2C)
#define ENABLE_ESPNOW_DISPLAY      1      // 1 = ESP32 Slave dong bo 2 chieu voi ESP8266 Master qua ESP-NOW v2
constexpr uint32_t ESPNOW_PUSH_INTERVAL_MS = 500UL;   // Phat dinh ky 2Hz + ban ngay lap tuc khi co thay doi su kien / PING / CMD
constexpr uint32_t ESPNOW_PEER_TIMEOUT_MS  = 15000UL; // Qua 15s khong thay PING -> van broadcast de Master tu ghep lai

// 3. CAU HINH SUPABASE DATABASE (24/7)
#define ENABLE_SUPABASE_PUSH    0      // 0 = Cloud Hub (qua ESP8266 Master -> EMQX) luu Supabase tap trung
const char* SUPABASE_URL      = "https://sqadoiwublxjkuuubyku.supabase.co";
const char* SUPABASE_API_KEY  = SEPCS_SECRET_SUPABASE_API_KEY;

// 4. CAU HINH PHAN CUNG MACH BAN ESP32 THAT
// So luong cam bien sieu am HC-SR04 co dinh tren mach ban: du 4 o — KHOP 100% sa ban that & BenchParking.ino (feat/ev-safety-lab):
//   Thu tu goc (19/12, ne chan strapping D2/D5/D12): A01 = D23->D35 | A02 = D26->VN(D39) | A03 = D18->D34 | A04 = D27->D14
#define ACTIVE_ULTRASONIC_COUNT 4

// Man hinh OLED 1.3" 128x64 SH1106 I2C (VCC=3V3 [CAM 5V!], GND=GND, SCL=D32, SDA=D21):
// Da bat mac dinh (= 1). Neu thao man hinh, mach tu dong phat hien khong co I2C 0x3C/0x3D va bo qua an toan.
#define ENABLE_OLED_SH1106      1

// 4 chan TRIG rieng biet cho 4 HC-SR04 -> ban luan phien xen ke (A01->A03->A02->A04), TRIET TIEU 100% nhieu cheo am thanh!
// Noi thang GPIO ESP32 -> TRIG HC-SR04 (khong can chia ap); ECHO giu nguyen qua chia ap 10k / (10k + 5.1k).
const uint8_t PIN_TRIG[4]     = {23, 26, 18, 27}; // A01(D23), A02(D26 — doi tu D5 strapping), A03(D18), A04(D27 — doi tu D2 strapping)
const uint8_t PIN_ECHO[4]     = {35, 39, 34, 14}; // A01(D35), A02(VN/D39 — doi tu D26), A03(D34 — doi tu D27), A04(D14); D34/D35/D39 input-only
const uint8_t PIN_CHARGER[4]  = {16, 19, 25, 17}; // 4 kenh PWM LED sac Active-LOW: A01(RX2), A02(D19 — doi tu D5 strapping), A03(D25), A04(TX2)
#define CHARGER_PWM_ACTIVE_LOW  1                 // 1 = Active-LOW (COM Relay = +3.3V, duty 255 = TAT, 0 = SANG 100%)
#define CHARGER_PWM_FREQ_HZ     5000

#define PIN_ONEWIRE_DATA        15     // Bus OneWire 4x DS18B20 (VCC=3V3, tro keo len 4.7k)
#define PIN_GAS_AOUT            36     // MQ-2 AO qua chia ap 10k / (10k + 5.1k) -> D36/VP (doi tu D34: D34 sat ECHO A01 D35, chinh day khi lam long ECHO)
#define PIN_SERVO_BARRIER       13     // Day tin hieu vang servo barie
#define PIN_FAN_PWM             4      // SIG toi MOS Module IRF520 (quat 5V + 2 LED xanh duong)
#define PIN_MASTER_RELAY        22     // IN cua Relay tong (HIGH dong COM-NO, LOW ngat)
#define PIN_BUZZER              33     // I/O coi 3 chan (VCC=3V3, Active-LOW: LOW keu, HIGH tat)

#define PIN_OLED_SDA            21     // I2C SDA cho OLED SH1106 (khong dung lam PWM sac!)
#define PIN_OLED_SCL            32     // I2C SCL cho OLED SH1106

const char* SLOT_IDS[4]       = {"A01", "A02", "A03", "A04"};

#define RELAY_CLOSED            HIGH   // Active-HIGH: HIGH dong COM-NO cap 3V3 cho nhanh LED sac
#define RELAY_TRIPPED           LOW    // Active-HIGH: LOW ngat Relay

#define BUZZER_ACTIVE_LEVEL     LOW    // Coi 3 chan mach that: LOW keu, HIGH tat
#define BUZZER_IDLE_LEVEL       HIGH

// Servo D13 gan dao chieu tren sa ban thuc te (dong bo chuan BenchParking.ino commit 91f9146):
//   1200 us = DONG (nam ngang), 950 us = GIUA, 680 us = MO an toan (tranh kich nguong nhua SG90!)
//   Xoay nhanh em 65 us / 10 ms (~80 ms cho hanh trinh 520 us — nhanh gap 4.7x!), giu 280 ms roi tu nha PWM chong re/ket!
constexpr uint16_t SERVO_CLOSED_US           = 1200;
constexpr uint16_t SERVO_MID_US              = 950;
// GIOI HAN CUNG (do thuc 18/12/2026): servo CHI MO TOI DA 680 us. Xung < 680 us (vd 500 us) keo SG90 qua hanh trinh
// -> dong dinh lon lam SUT AP nguon 5V chung -> OLED tren ESP32 KHONG SANG. Khong giam SERVO_OPEN_US / SERVO_MIN_SAFE_US duoi 680.
constexpr uint16_t SERVO_OPEN_US             = 680;   // MO an toan 680 us (gioi han toi da, xem ghi chu tren)
constexpr uint16_t SERVO_PRESET_US[3]        = {SERVO_MID_US, SERVO_CLOSED_US, SERVO_OPEN_US};
constexpr uint16_t SERVO_MIN_SAFE_US         = 680;   // Chan moi xung (Web/Camera/Serial) khong xuong duoi 680 us -> tranh sut ap tat OLED
constexpr uint16_t SERVO_MAX_SAFE_US         = 2400;
constexpr uint16_t SERVO_STEP_US             = 65;
constexpr uint32_t SERVO_STEP_INTERVAL_MS    = 10;
constexpr uint32_t SERVO_SETTLE_MS           = 280;
constexpr uint8_t  SERVO_LEDC_CHANNEL        = 0;     // Kenh 0 / Timer 0 (50 Hz, 16-bit) — tach biet hoan toan voi Quat!
constexpr uint8_t  FAN_LEDC_CHANNEL          = 4;     // Kenh 4 / Timer 2 (5000 Hz, 8-bit) — tranh xung dot timer voi Servo!
constexpr uint8_t  CHARGER_LEDC_CHANNELS[4]  = {2, 3, 6, 7}; // Timer 1 & 3 (5000 Hz, 8-bit) — tach han Timer 0 Servo!

// Gan ROM co dinh cho 4 dau do DS18B20 thuc te (tuy chon):
// - De nguyen toan so 0x00 -> mach tu dong quet & gan 1-1 theo thu tu phat hien tren bus OneWire.
// - Muon khoa dung dau do vao tung o A01..A04: mo Serial Monitor 115200 luc khoi dong
//   copy 8 byte ROM cua tung cam bien dan vao bang ben duoi.
const uint8_t SLOT_ROM_OVERRIDE[4][8] = {
    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, // A01
    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, // A02
    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, // A03
    {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}  // A04
};

#if ENABLE_OLED_SH1106
    #include <Wire.h>
    #include <U8g2lib.h>
    // Truyen ro PIN_OLED_SCL (D32) & PIN_OLED_SDA (D21) de U8g2 KHONG reset I2C ve mac dinh D22 (trung chan Relay!)
    // Ho tro ca 2 chip pho bien: SSD1306/SSD1315 0.96" (mac dinh — dung lenh 0x8D 0x14) & SH1106 1.3"
    U8G2_SSD1306_128X64_NONAME_F_HW_I2C oledSsd1306(U8G2_R0, U8X8_PIN_NONE, PIN_OLED_SCL, PIN_OLED_SDA);
    U8G2_SH1106_128X64_NONAME_F_HW_I2C  oledSh1106(U8G2_R0, U8X8_PIN_NONE, PIN_OLED_SCL, PIN_OLED_SDA);
    U8G2*   activeOled     = &oledSsd1306;
    bool    oledUseSh1106  = false; // Mac dinh SSD1306/SSD1315; go Serial "SH1106" / "SSD1306" de doi
    bool    oledFlipped180   = false; // Mac dinh 0 do (xuoi chieu tren sa ban); go "FLIP" de dao 180 do neu can
bool    oledMirrorH      = false; // Go "MIRROR" neu chu bi nguoc guong trai<->phai
bool    oledReverseSlots = true;  // Hien thi A4 A3 A2 A1 tren OLED; go "REVBOX" de doi lai A1..A4
    bool    oledReady      = false;
    uint8_t oledI2cAddr    = 0x3C;
#endif

// 5. NGUONG AN TOAN PCCC, HIEU CHUAN MQ-2 & CHU KY
#define DIST_PARKED_LIMIT       15.0f  // <= 15.0 cm -> CO XE. Do thuc 18/12: xe 8.7-11.8 cm (than xe cong lam so dao dong)
#define DIST_EMPTY_LIMIT        22.0f  // >= 22.0 cm (so hop le) -> TRONG. Do thuc 18/12: o trong 32-37 cm -> hysteresis rong 7 cm
constexpr uint32_t ULTRA_DROPOUT_HOLD_MS = 6000UL;  // Mat tieng vong (200) khi DANG co xe: giu so hop le cuoi toi 6s
float         ultraLastValidCm[4]  = {200.0f, 200.0f, 200.0f, 200.0f};
unsigned long ultraOorSinceMs[4]   = {0, 0, 0, 0};
constexpr uint32_t ULTRA_OOR_CONFIRM_MS = 1800UL;   // O trong: mat vong lien tuc >= 1.8s (~3 chu ky) moi bao >200
// Hieu chinh HC-SR04 tung o: d_dung = gain * d_do + offset (ap cho tung xung, truoc Median/Kalman). Luu NVS "sepcs_cal".
float ultraCalGain[4]      = {1.0f, 1.0f, 1.0f, 1.0f};
float ultraCalOffsetCm[4]  = {0.0f, 0.0f, 0.0f, 0.0f};
float ultraCalP1Raw[4]     = {0.0f, 0.0f, 0.0f, 0.0f};   // Diem 1 da do (0 = chua co) cho hieu chinh 2 diem
float ultraCalP1True[4]    = {0.0f, 0.0f, 0.0f, 0.0f};
constexpr float ULTRA_CAL_MIN_GAIN = 0.80f;            // Gain ngoai 0.80..1.25 -> tu choi (dat tam sai / do nham)
constexpr float ULTRA_CAL_MAX_GAIN = 1.25f;
constexpr float ULTRA_CAL_MIN_SPAN_CM = 4.0f;          // 2 moc phai cach nhau >= 4cm
#define TEMP_WARN_LIMIT         40.0f  // >= 40C: Canh bao P3, quat D4 toi thieu 80% (Yeu)
#define TEMP_HIGH_LIMIT         50.0f  // >= 50C: Quat 100% (Manh)
#define TEMP_DANGER_LIMIT       60.0f  // >= 60C: Ngat khan PCCC, quat 100%
#define ROR_LIMIT               0.5f   // >= 0.5 C/s: Ngat khan PCCC

// Hieu chuan MQ-2 (thay MQ-135 tu 22/12) tren mach that qua bo chia ap 10k / (10k + 5.1k) (ty le 15.1/25.1 = 0.6016):
//   AO max 5.0V -> V_D36 max ~3.01V (~3700 ADC tren ESP32 12-bit).
//   Do thuc 22/12 (lenh DIAG): khong khi sach MQ-2 chi 0..77 ADC (TB 10..22) -> nam trong vung chet ADC ESP32.
//   => BO quy tac "thap = roi day" cua MQ-135 (truoc: < 40 ADC = loi): voi dien tro keo xuong 10k, roi day va
//      khong khi sach deu ~0 ADC, khong phan biet duoc. Chi con bao loi khi 8 mau dao dong > GAS_UNSTABLE_SPREAD.
//   (Luu y: MQ-2 can ~20-60 giay lam nong; nguong % ben duoi giu nhu cu, CAN HIEU CHUAN LAI bang khi that.)
#define GAS_ADC_MAX             3700
#define GAS_UNSTABLE_SPREAD     700    // 8 mau trong 1 lan doc lech > 700 ADC -> tiep xuc chap chon
#define GAS_BAD_STREAK          3      // 3 lan doc xau lien tiep -> bao loi cam bien khi
#define GAS_GOOD_STREAK         10     // 10 lan doc tot lien tiep -> het loi
#define GAS_WARN_PCT            40   // >= 40%: Quat toi thieu 80% (Yeu) — khi nen phong ~19% khong bao P3 gia
#define GAS_HIGH_PCT            50     // >= 50%: Quat 100% (Manh) (22/12: 70 -> 50, nam duoi nguong PCCC 60%)
#define GAS_FIRE_PCT            60     // 22/12 (yeu cau): khi gas >= 60% -> PCCC (truoc 90%)
#define GAS_FIRE_LIMIT          ((GAS_ADC_MAX * GAS_FIRE_PCT) / 100)   // = 2220 ADC: Ngat khan PCCC
constexpr uint32_t GAS_HOLD_MS  = 1500UL; // Chong nhieu xung gia MQ-2: duy tri >= nguong lien tuc 1.5s moi kich P0

// Bo loc sieu am HC-SR04 4 tang — BAN LUAN PHIEN 4 CHAN TRIG RIENG + NGAT CUNG IRAM_ATTR + BU NHIET DO DS18B20:
//   Tang 1: Ban xen ke A01->A03->A02->A04 (3 mau/o, cach 28ms khu doi am, 0% nhieu cheo) -> Median-3 + trung binh inlier ±2.5cm
//   Tang 2: Innovation Gating (nhay > 6.0cm xac nhan 2 chu ky -> chot thang so thuc, chan xung gia 1 chu ky!)
//   Tang 3: Bo loc Kalman 1D vo huong (Q=0.15, R=0.65) bam muot va on dinh ±0.1cm
//   Tang 4: Deadband min 2 vung (0.20cm <= 16cm; 0.40cm > 16cm) + hien thi chuan 0.1cm + Miss Tolerance 3
constexpr uint32_t ECHO_WINDOW_US              = 18000UL; // 18ms (~310cm, du lon hon tam hop le 200cm va khong treo khi OOR)
constexpr size_t   ULTRASONIC_BURST_SAMPLES    = 3;
constexpr uint32_t ULTRASONIC_INTER_PING_MS    = 28UL;    // Nghi 28ms giua 2 xung xen ke (~112ms giua 2 lan ban cua cung 1 o)
constexpr float    ULTRASONIC_INLIER_TOL_CM    = 2.5f;
// Phat hien NHIEU CHEO sieu am: 1 xung cua o i lech khoi median cua chinh no > XTALK_OWN_DEV_CM nhung trung (<= XTALK_MATCH_CM)
// so do cua o j khac -> o i dang bat tieng vong con sot cua o j. Ty le trung binh truot (EWMA) >= XTALK_ON -> bao loi, <= XTALK_OFF -> het.
constexpr float    XTALK_OWN_DEV_CM            = 3.0f;
constexpr float    XTALK_MATCH_CM              = 0.6f;
constexpr float    XTALK_EWMA_ALPHA            = 0.05f;
constexpr float    XTALK_ON_RATE               = 0.10f;   // tinh chinh tren du lieu that 20/12: A02 bat vong A03/A01, khong bao nham o khac
constexpr float    XTALK_OFF_RATE              = 0.03f;
float   ultraXtalkRate[4]   = {0, 0, 0, 0};     // ty le xung bi nhieu cheo (0..1)
bool    ultraXtalkFault[4]  = {false, false, false, false};
int8_t  ultraXtalkFrom[4]   = {-1, -1, -1, -1};  // o gay nhieu gan nhat
uint32_t ultraXtalkHits[4]  = {0, 0, 0, 0};     // tong so xung nhieu cheo tu khi khoi dong
unsigned long ultraXtalkLowSinceMs[4] = {0, 0, 0, 0};  // ty le <= XTALK_OFF_RATE tu luc nay
constexpr uint32_t XTALK_CLEAR_HOLD_MS = 30000UL;      // phai thap lien tuc 30 s moi xoa loi (chong bao / het nhap nhay)
constexpr float    KF_ULTRA_Q                  = 0.15f;   // Nhieu qua trinh (on dinh khi dung yen, bam muot khi xe di chuyen)
constexpr float    KF_ULTRA_R                  = 0.65f;   // Phuong sai nhieu do thap nho ngat cung IRAM_ATTR + 0 nhieu cheo
constexpr float    KF_ULTRA_SPIKE_R            = 24.0f;   // Phuong sai cuc lon cho xung nhay dot ngot 1 chu ky -> triet tieu nhay gia!
constexpr float    KF_ULTRA_JUMP_GATE_CM       = 6.0f;    // Nguong phat hien nhay dot ngot (>6.0cm can xac minh 2 chu ky)
constexpr float    KF_ULTRA_STEP_AGREE_CM      = 3.0f;    // 2 chu ky lech nhau <= 3.0cm -> chot ngay gia tri moi!
constexpr float    KF_ULTRA_MAX_STEADY_STEP_CM = 3.5f;    // Chan buoc nhay toi da moi chu ky khi chua xac nhan doi trang thai
constexpr float    ULTRASONIC_NEAR_ZONE_CM     = 16.0f;   // Deadband min 0.20cm phu tron vung <= 16cm quanh moc 10.0cm!
constexpr float    ULTRASONIC_NEAR_DEADBAND_CM = 0.20f;
constexpr float    ULTRASONIC_FAR_DEADBAND_CM  = 0.40f;
constexpr uint8_t  ULTRASONIC_MISS_TOLERANCE   = 3;
constexpr uint32_t AUTO_BARRIER_MIN_OPEN_MS    = 900UL;  // Giu mo toi thieu 0.9s (Camera Kalman 1D da giu 1.25s) de khong chan lenh DONG hop le!

// Tan so PWM cho MOS Module IRF520 (5kHz khong nhay LED; neu quat 5V keu rit co the doi thanh 1000 hoac 25000)
#define FAN_PWM_FREQ_HZ         5000
#define FAN_KICKSTART_MS        600UL  // Kich 100% trong 600ms khi quat 5V khoi dong tu 0% len muc < 100%

constexpr int      FAN_PCT_OFF               = 0;       // Tat (mac dinh)
constexpr int      FAN_PCT_LOW               = 80;      // Yeu (nhiet do cao >= 40C)
constexpr int      FAN_PCT_HIGH              = 100;     // Manh (nguy hiem P0: nhiet >= 60C / gas >= 3350)
constexpr int      DEFAULT_FAN_PCT           = FAN_PCT_OFF;
constexpr uint32_t PARK_CONFIRM_MS            = 15000UL; // Du phong 1 minh HC-SR04 (mat Camera): 15s chong nhieu
constexpr uint32_t PARK_FAST_DUAL_CONFIRM_MS  = 3000UL;  // Dong thuan kep (Camera AI + HC-SR04): xac nhan nhanh 3s!
constexpr uint32_t EMPTY_CONFIRM_MS           = 2500UL;  // Doc lap HC-SR04: duy tri >= 12.0cm lien tuc 2.5s xac nhan ROI O
constexpr uint32_t EMPTY_FAST_DUAL_CONFIRM_MS = 1000UL;  // Dong thuan kep (Camera bao TRONG + HC-SR04 > 10.0cm): 1.0s xac nhan ROI O!
constexpr uint32_t CYCLE_INTERVAL_MS         = 600UL;   // Chu ky quet 600ms (chua 5 xung sieu am loc 3 tang ~140ms; UDP/Servo van <10ms!)
constexpr uint32_t DS18B20_CONV_MS           = 780UL;   // Thoi gian chuyen doi 12-bit DS18B20 (non-blocking)
constexpr uint32_t MQTT_PUB_INTERVAL_MS      = 1000UL;  // Heartbeat EMQX 1s khi dung yen (doi trang thai ban tuc thi!)
constexpr uint32_t SUPABASE_INTERVAL_MS      = 15000UL; // Luu lich su Supabase moi 15s (tu nhuong Hub khi Hub online)
constexpr uint32_t MQTT_RETRY_MS             = 5000UL;  // Thu noi lai EMQX moi 5s neu rot mang

// 6. DOI TUONG & BIEN TRANG THAI
OneWire oneWire(PIN_ONEWIRE_DATA);
DallasTemperature tempSensors(&oneWire);

bool          servoReady               = false;
bool          servoInitialized         = false;
bool          servoActive              = false;
bool          servoManualPulseOverride = false;
uint16_t      servoCurrentUs           = SERVO_CLOSED_US;
uint16_t      servoTargetUs            = SERVO_CLOSED_US;
uint32_t      servoLastStepMs          = 0;
uint32_t      servoReachedMs           = 0;
uint32_t      servoLastActiveMs        = 0;

WiFiClientSecure mqttNet;
PubSubClient mqtt(mqttNet);
#if ENABLE_LAN_EDGE_SYNC
WiFiUDP       lanUdp;
bool          lanUdpStarted    = false;
IPAddress     camEdgeIp;
uint16_t      camEdgePort      = 0;
unsigned long lastCamEdgeRxMs  = 0;
IPAddress     lastHubLanIp;
uint16_t      lastHubLanPort   = 0;
unsigned long lastHubLanRxMs   = 0;
unsigned long lastEdgeBeaconMs = 0;
uint32_t      lastSyncSeq      = 0;
String        lastEdgePeerRole = "none";
#endif
String    lastEventSig   = "";

DeviceAddress slotAddresses[4];
int           slotToIndex[4]       = {0, 1, 2, 3};
bool          sensorMapped[4]      = {false, false, false, false};

float distances[4]                 = {200.0f, 200.0f, 200.0f, 200.0f};
bool  ultraHasState[4]             = {false, false, false, false};
float ultraKfX[4]                  = {200.0f, 200.0f, 200.0f, 200.0f};
float ultraKfP[4]                  = {1.0f, 1.0f, 1.0f, 1.0f};
float ultraJumpCandCm[4]           = {200.0f, 200.0f, 200.0f, 200.0f};
uint8_t ultraJumpStreak[4]         = {0, 0, 0, 0};
float ultraDisplayCm[4]            = {200.0f, 200.0f, 200.0f, 200.0f};
float ultraLastRawCm[4]            = {200.0f, 200.0f, 200.0f, 200.0f};
uint8_t ultraMissCount[4]          = {0, 0, 0, 0};
uint8_t ultraNoEchoStreak[4]       = {0, 0, 0, 0};
bool    slotUltraFault[4]          = {false, false, false, false};
bool    slotUltraOutOfRange[4]     = {false, false, false, false};
unsigned long parkHoldStartMs[4]   = {0, 0, 0, 0};
unsigned long parkDropStartMs[4]   = {0, 0, 0, 0};
unsigned long emptyHoldStartMs[4]  = {0, 0, 0, 0};
uint16_t parkConfirmSec[4]         = {0, 0, 0, 0};
bool  isOccupied[4]                = {false, false, false, false};
float temperatures[4]              = {25.0f, 25.0f, 25.0f, 25.0f};
float prevTemps[4]                 = {25.0f, 25.0f, 25.0f, 25.0f};
float tempRates[4]                 = {0.0f, 0.0f, 0.0f, 0.0f};
bool  tempProbeActive[4]           = {false, false, false, false};
bool  wasProbeActive[4]            = {false, false, false, false};
bool  slotTempFault[4]             = {false, false, false, false};
bool  slotLiveTempOk[4]            = {false, false, false, false};
float slotLiveTempC[4]             = {0.0f, 0.0f, 0.0f, 0.0f};
// Hieu chuan DS18B20 (TCAL): t_dung = t_tho + tempOffsetC[i], luu NVS "sepcs_tcal"
float tempOffsetC[4]               = {0.0f, 0.0f, 0.0f, 0.0f};
float slotRawTempC[4]              = {0.0f, 0.0f, 0.0f, 0.0f};
constexpr float TCAL_MAX_OFFSET_C  = 12.0f;   // |offset| toi da (lon hon -> nghi dau do hong / dat sai cho)
constexpr uint8_t TCAL_SAMPLES     = 8;       // So lan chuyen doi lay trung binh (~1 s/lan)
uint8_t tcalSamplesLeft            = 0;       // > 0: dang lay mau cho TCAL AUTO / TCAL REF
float   tcalRefC                   = NAN;     // NAN = AUTO (can ve trung vi 4 dau do), con lai = nhiet ke chuan
float   tcalAcc[4]                 = {0.0f, 0.0f, 0.0f, 0.0f};
uint8_t tcalCnt[4]                 = {0, 0, 0, 0};
uint8_t tempBadStreak[4]           = {0, 0, 0, 0};
uint8_t tempGoodStreak[4]          = {0, 0, 0, 0};
uint8_t rorSpikeStreak[4]          = {0, 0, 0, 0};
unsigned long lastSlotTempMs[4]    = {0, 0, 0, 0};
int   chargingPower[4]             = {0, 0, 0, 0};
float slotSocPct[4]                = {0.0f, 0.0f, 0.0f, 0.0f};
uint8_t slotTargetSoc[4]           = {100, 100, 100, 100}; // Mac dinh 100%; chi tai khoan da dang nhap moi chon 80/90/100
bool  slotChargeSessionInit[4]     = {false, false, false, false};
bool  slotChargeFull[4]            = {false, false, false, false};
// Ly do NGAT SAC giua chung (xe con trong o, chua day) -> Camera hien DISCHARGED. 0=khong, 1=MANUAL, 2=UNPLUG, 3=RELAY
enum : uint8_t { STOP_NONE = 0, STOP_MANUAL = 1, STOP_UNPLUG = 2, STOP_RELAY = 3 };
uint8_t slotStopReason[4]          = {STOP_NONE, STOP_NONE, STOP_NONE, STOP_NONE};
static const char* const STOP_REASON_STR[4] = {"", "MANUAL", "UNPLUG", "RELAY"};
unsigned long slotLastSocTickMs[4] = {0, 0, 0, 0};
unsigned long slotRampElapsedMs[4] = {0, 0, 0, 0};         // Thoi gian ramp 0 -> 100% PWM (0 -> 3.3V)
unsigned long slotDropSinceMs[4]   = {0, 0, 0, 0};         // Chong nhay cat relay do nhieu Camera thoang qua
unsigned long slotBadAlignSinceMs[4] = {0, 0, 0, 0};       // Chong nhay bao lech / hien QR khi cam day thoang qua
char  webPortalUrlOverride[64]     = "";
constexpr uint32_t ALIGN_DROP_DEBOUNCE_MS  = 2200UL;       // Mat day/occ lien tuc >= 2.2s moi cat xe dang sac
constexpr uint32_t CAM_LINK_TIMEOUT_MS     = 5000UL;       // Khong nhan goi Camera > 5s -> coi nhu MAT CAMERA (22/12: 15s -> 5s)
constexpr float    CAM_DERATE_PCT_PER_S    = 10.0f;        // Mat Camera: tran cong suat giam dan 10%/s (100% -> 50% trong ~5s)
constexpr uint32_t CAM_DEGRADE_CONFIRM_MS  = 5000UL;       // Camera bao bi che / khong kha dung lien tuc >= 5s -> tran 50% PWM
bool          slotAlignLatched[4]    = {false, false, false, false}; // Chot ALIGNED tu khi xe do thang toi khi sieu am bao xe roi o
unsigned long slotCamBadSinceMs[4]   = {0, 0, 0, 0};                 // Camera bao lech / cheo lien tuc tu luc nay (bo chot khi >= ALIGN_LATCH_RELEASE_MS)
int8_t        slotLoadProbe[4]       = {-1, -1, -1, -1};   // Xung moi khi khong co Camera: -1 chua do, 0 = chua cam sung (ho mach), 1 = da cam sung
uint8_t       slotOpenStreak[4]      = {0, 0, 0, 0};
uint8_t       slotPlugStreak[4]      = {0, 0, 0, 0};   // So lan lien tiep xung moi thay sung DA CAM
constexpr uint32_t PLUG_LOCK_MS            = 10000UL;      // Xe vua do DUNG vi tri -> khoa trang thai 10s cho nguoi cam sac (22/12: 5s -> 10s)
unsigned long slotPlugLockStartMs[4] = {0, 0, 0, 0};      // 0 = chua khoa
bool          slotPlugLockDone[4]    = {false, false, false, false};
constexpr uint32_t ALIGN_LATCH_RELEASE_MS  = 3000UL;       // Camera bao lech/cheo lien tuc >= 3 s (o chua sac) -> bo chot ALIGNED, uu tien Camera
constexpr uint32_t BAD_ALIGN_CONFIRM_MS    = 1000UL;       // Lech lien tuc >= 1.0s moi hien QR / bao lech
constexpr uint32_t QR_SHOW_MS              = 10000UL;      // Do lech: hien QR + thong bao 10s
constexpr uint32_t QR_HIDE_MS              = 5000UL;       // ... roi ve man hinh thuong 5s, lap lai toi khi het lech
constexpr uint32_t CHARGE_RAMP_UP_MS       = 10000UL;      // Ramp mem 0 -> 3.3V (0 -> 100% PWM) trong dung 10 giay
// Xe MOI duoc cap sac: ha ap mem cac o DANG SAC con lai de on dinh nguon, giu muc thap roi tang dan lai nhu ramp binh thuong.
constexpr uint8_t  NEW_PLUG_DIP_PCT        = 50;           // Cac o dang sac giam con 50% muc PWM hien tai
constexpr uint32_t NEW_PLUG_DIP_HOLD_MS    = 3000UL;       // Giu muc ha ap 3s (trung luc xe moi ramp 0 -> 30%) roi moi tang lai
unsigned long slotDipHoldUntilMs[4] = {0, 0, 0, 0};       // 0 = khong ha ap; > 0 = dang giu muc ha ap toi moc millis() nay
constexpr float    SOC_START_PCT           = 0.0f;         // SoC khoi diem mo phong (khi tat RANDOM_START_SOC)
constexpr bool     RANDOM_START_SOC        = true;         // 1 = muc pin ngau nhien moi lan cam (4 nhom tinh huong)
constexpr float    SOC_TAPER_START_PCT     = 70.0f;        // Giu dinh 100% toi 70% SoC, > 70% giam dan ve moc dat
constexpr float    SOC_FULL_RATE_PCT_PER_S = 1.15f;        // Toc do tang SoC tai 100% PWM (~10s ramp + ~55s dinh + ~15-45s giam)
int   manualChargerPwm[4]          = {-1, -1, -1, -1}; // -1 = tu dong, 0..100 = test PWM thu cong qua Serial (bi cat khi P0)
bool  chargerPwmReady[4]           = {false, false, false, false};
bool  chargerBreathMode[4]         = {false, false, false, false}; // Hieu ung len/xuong muot lien tuc de test PWM
bool  slotChargeAllowed[4]         = {true, true, true, true};
bool  slotApprovedForCharge[4]     = {false, false, false, false};
bool  camLinkOnline                = false;
unsigned long lastCamSyncMs        = 0;
bool  hasCamOccupiedField          = false;
bool  camOccupied[4]               = {false, false, false, false};
bool  camCableConnected[4]         = {false, false, false, false};
bool  camAligned[4]                = {true, true, true, true};
uint8_t camAlignCode[4]            = {0, 0, 0, 0}; // 0=NONE, 1=ALIGNED, 2=TILTED, 3=MISALIGNED
uint8_t camCableCode[4]            = {0, 0, 0, 0}; // 0=NONE, 1=IN_SLOT_UNPLUGGED, 2=CONNECTED
bool  camOccluded                  = false;
bool  camPcccAlarm                 = false;
// Nguon gay ngat khan P0
enum TripSource : uint8_t { TRIP_MANUAL = 1, TRIP_CAMERA = 2, TRIP_HEAT = 4, TRIP_GAS = 8 };
uint8_t tripSources                 = 0;
uint8_t heatTripTempMask            = 0;   // Log P0 (21/12): bit i = o i vuot T >= 60C trong chu ky nay
uint8_t heatTripRorMask             = 0;   // Log P0 (21/12): bit i = o i co RoR >= 0.5C/s x2 (T >= 35C) trong chu ky nay
uint8_t p0LoggedSources             = 0;   // Cac nguon P0 da in log (moi nguon chi in 1 lan cho toi khi reset)
bool    logTn2                      = false;   // Lenh Serial "TN2 ON/OFF": xuat so lieu do sieu am (3 xung + Kalman) cho bao cao
constexpr uint32_t SAFE_STABLE_MS   = 15000UL;  // Bo dem on dinh an toan (Reset P0 / tra quat binh thuong): 5s -> 15s

int   gasValue                     = 0;
int   gasPct                       = 0;
bool  gasSensorOk                  = true;   // MQ-2 tiep xuc tot (false = chap chon: 8 mau dao dong qua lon)
unsigned long gasHighSinceMs       = 0;
float maxTempC                     = 25.0f;
bool  anyTempProbeActive           = false;
int   parkedCount                  = 0;
int   faultedSlotCount             = 0;
bool  anyCarParked                 = false;
bool  warmOverheat                 = false;
float safetyMaxTempC               = -50.0f; // Max nhiet do song cua TAT CA dau do
bool  safetyTempValid              = false;
bool  fanCooldownLatched           = false;  // Da vuot nguong nguy hiem -> giu quat 100% den khi an toan han (<40C & gas < nguong canh bao)
unsigned long fanCooldownSafeSinceMs = 0;
bool  sensorEmergency              = false;
bool  p0SafetyLatched              = false;
unsigned long safeBelowSinceMs     = 0;
bool  safeForResetNow              = false;
unsigned long resetWaitRemainMs    = 0;
bool  manualEmergency              = false;
bool  systemStopped                = false;
bool  isEmergency                  = false;
bool  manualBarrierOpen            = false;
unsigned long lastAutoBarrierOpenMs = 0;
unsigned long manualGateOverrideStartMs = 0;
bool  manualGateOverrideActive     = false;
bool  manualBuzzerOn               = false;
int8_t manualRelayMode             = -1;
constexpr unsigned long SESSION_RESET_LEAVE_MS = 5000UL;    // Xe roi o lien tuc >= 5s -> phien sac moi khi xe vao lai
constexpr unsigned MQTT_BUFFER_BYTES    = 4096;   // ban tin day du gui Web qua EMQX (truoc 2560: kich ban 4 o loi/sac co the vuot)
constexpr unsigned UDP_STATUS_MAX_BYTES = 1400;   // Bo dem WiFiUDP = 1460 byte: ban tin dai hon nguong nay gui qua socket lwIP (sendUdpLarge)
constexpr int      PROBE_SAMPLES    = 8;      // Xung moi: 8 lan / chan
constexpr uint32_t PROBE_FLOAT_US   = 50;     // Tha noi 50us roi doc (PSCAN: kin 18/20, ho 0/20)
constexpr int      PROBE_CLOSED_MIN = 5;      // >= 5/8 HIGH -> mach kin
constexpr int      PROBE_OPEN_MAX   = 1;      // <= 1/8 HIGH -> ho mach    // Relay tong D22 dieu khien tay: -1 = TU DONG, 0 = TAT, 1 = BAT (P0/P1 van uu tien ngat)
constexpr int      PDIAG_SAMPLES             = 5;      // PDIAG: doc 5 lan / chan, lay da so
constexpr uint32_t PDIAG_RELAY_ON_SETTLE_MS  = 150UL;  // cho relay dong han
constexpr uint32_t PDIAG_RELAY_OFF_SETTLE_MS = 300UL;  // cho relay nha + tu nguon LED xa het
int   manualFanLevel               = -1;
bool  manualFanOverrideP3          = false; // Chi tat san P3 khi gui F<n>! thu cong (P0 van luon 100%)
int   effectiveFanPct              = 0;
int   lastAppliedFanPct            = 0;
bool  fanKickActive                = false;
unsigned long fanKickEndMs         = 0;
bool  relayCurrentlyClosed         = false;
unsigned long relayTestUntilMs     = 0;
bool  buzzerCurrentlyOn            = false;

String currentFsmState             = "NORMAL";
String prevFsmState                = "NORMAL";
String activePriorityLevel         = "P5";
String activePriorityReason        = "Standby Zero-Power (0/4 xe - Ngat Relay D22)";

bool          tempConversionPending = false;
unsigned long tempConversionStartMs = 0;
unsigned long lastTempReadMs        = 0;
unsigned long lastCycleMs           = 0;
unsigned long lastMqttPubMs         = 0;
unsigned long lastMqttTryMs         = 0;
unsigned long lastSupabaseMs        = 0;
unsigned long lastWifiTryMs         = 0;
unsigned long lastSerialLogMs       = 0;
unsigned long lastOledDrawMs        = 0;

