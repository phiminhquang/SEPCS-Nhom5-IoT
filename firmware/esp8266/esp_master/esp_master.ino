/**
 * =========================================================================================
 * SEPCS — ESP8266 MASTER GATEWAY + MAN HINH I2C (COM4)
 * =========================================================================================
 * Kien truc phan tang Master - Slave:
 *   [Camera Vision (PC)] <== Wi-Fi LAN UDP :18892 (Xu ly bien ~5-15ms) ==> [ESP32 SLAVE (COM3)]
 *                                                                                 |  ^
 *                                                   ESP-NOW v2 (2 chieu ~3ms)     |  | Lenh Web /control
 *                                                   Trang thai thuc 65 byte       v  | (Barie/Relay/Quat/Sac)
 *   [EMQX Cloud / Web SEPCS] <== Wi-Fi + MQTT TLS :8883 ==> [ESP8266 MASTER (COM4) + Man hinh I2C]
 *
 * Chuc nang chinh cua ESP8266 MASTER (COM4):
 *   1. Tu dong ket noi Wi-Fi 2.4GHz (3 mang du phong) -> tu dong trung kenh Wi-Fi voi ESP32 Slave.
 *      Neu mat Wi-Fi router, tu chuyen sang che do quet kenh ESP-NOW CH 1..13 de van ghep cap duoc ESP32!
 *   2. Tu dong tim & ghep cap 2 chieu voi ESP32 Slave qua ESP-NOW (tu hoc MAC, khong can nhap tay).
 *   3. Man hinh I2C (tu dong nhan OLED 0.96" SSD1306 / 1.3" SH1106 @ 0x3C-0x3D hoac LCD 16x2 @ 0x27-0x3F):
 *      - Khi khoi dong: hien thi ro trang thai dang ket noi Wi-Fi & ket noi ESP32.
 *      - Khi da ket noi ESP32: hien thi thong bao thanh cong roi chuyen sang man hinh DON GIAN:
 *        so xe hien tai (0/4 XE, 1/4 XE, 2/4 XE...) va so o trong (O TRONG: 4/4, 3/4...).
 *      - Bam nut FLASH (GPIO0) tren NodeMCU de xem them trang chi tiet 4 o hoac thong so ket noi.
 *   4. Dam nhiem giao tiep Web SEPCS qua EMQX Cloud (MQTT TLS :8883):
 *      - Day toan bo trang thai he thong (sepcs/v1/lot1/status + /lwt) len Web & Cloud Hub (Supabase).
 *      - Nhan lenh dieu khien tu Web (sepcs/v1/lot1/control) va chuyen tuc thi xuong ESP32 Slave qua ESP-NOW!
 *
 * Dau noi I2C tren ESP8266 NodeMCU:
 *   - OLED I2C: VCC -> 3V3, GND -> G (GND), SCL -> D5 (GPIO14), SDA -> D6 (GPIO12) [du phong D1/D2]
 *   - LCD 16x2: VCC -> VIN/VU (5V), GND -> G (GND), SCL -> D5 (GPIO14), SDA -> D6 (GPIO12) [du phong D1/D2]
 *
 * Lenh Serial Monitor (115200 baud):
 *   INFO | SCAN | RESYNC | SSD1306 | SH1106 | FLIP
 * =========================================================================================
 */

#include <Arduino.h>
#include <stddef.h>
#include <ESP8266WiFi.h>
// 22/12/2026: chuyen tu EMQX Cloud (TLS 8883) sang broker Mosquitto noi bo tren may tinh (TCP 1883, khong TLS).
// Dat 1 de quay lai broker cloud co TLS.
#define MQTT_USE_TLS 0
#if MQTT_USE_TLS
#include <WiFiClientSecureBearSSL.h>
#endif
#include <PubSubClient.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <qrcode.h>

extern "C" {
    #include <espnow.h>
    #include <user_interface.h>
}

#if defined(__has_include)
#if __has_include("Secrets.h")
#include "Secrets.h"
#endif
#endif
#ifndef SEPCS_SECRET_MQTT_PASS
#define SEPCS_SECRET_MQTT_PASS ""
#endif
#ifndef SEPCS_SECRET_MQTT_LAN_HOST
#define SEPCS_SECRET_MQTT_LAN_HOST ""   // "" = dung gateway Wi-Fi (may tinh phat hotspot 192.168.137.1)
#endif

// 1. CAU HINH WI-FI & BROKER MQTT (MASTER DAM NHIEM WEB)
#include "src/wifi_profiles.h"   // 21/12: danh sach Wi-Fi tach thanh module src/wifi_profiles.{h,cpp}
uint8_t     activeWifiSlot    = 0;

#if MQTT_USE_TLS
const char*    MQTT_HOST   = "m116b616.ala.asia-southeast1.emqxsl.com";
const uint16_t MQTT_PORT   = 8883;
#else
// Broker noi bo: IP lay luc ket noi (gateway hotspot) - xem resolveMqttBroker() trong s11
const char*    MQTT_HOST   = SEPCS_SECRET_MQTT_LAN_HOST;
const uint16_t MQTT_PORT   = 1883;
#endif
const char*    MQTT_USER   = "sepcs_device";
const char*    MQTT_PASS   = SEPCS_SECRET_MQTT_PASS;
const char*    MQTT_PREFIX = "sepcs/v1/lot1";

// 2. CAU HINH PHAN CUNG ESP8266 NODEMCU
constexpr uint8_t PIN_I2C_SDA_DEFAULT = 14; // D5 (GPIO14) — uu tien D5(SDA)/D6(SCL)
constexpr uint8_t PIN_I2C_SCL_DEFAULT = 12; // D6 (GPIO12) — uu tien D5(SDA)/D6(SCL)
constexpr uint8_t PIN_BTN_MODE        = 0;  // Nut FLASH (D3 / GPIO0), Active-LOW
constexpr uint8_t PIN_STATUS_LED      = LED_BUILTIN; // GPIO2, Active-LOW

constexpr uint32_t CHANNEL_HOP_MS        = 240UL;  // Chi dung khi hoan toan khong co Wi-Fi router
constexpr uint32_t PING_SEARCH_MS        = 800UL;  // Ban PING tim ESP32 tren kenh Wi-Fi moi 0.8s
constexpr uint32_t KEEPALIVE_PING_MS     = 2500UL; // Giu ket noi 2 chieu moi 2.5s khi da ghep cap
constexpr uint32_t LINK_TIMEOUT_MS       = 6500UL; // Qua 6.5s mat goi tu ESP32 -> bao mat ket noi & tim lai
constexpr uint32_t DISPLAY_REFRESH_MS    = 300UL;  // Lam moi man hinh dinh ky
constexpr uint32_t LOADING_REFRESH_MS    = 90UL;   // Toc do thanh loading % muot
constexpr uint32_t I2C_HOTPLUG_MS        = 3000UL; // Thu do lai man hinh neu chua cam / vua cam lai
constexpr uint32_t MQTT_RETRY_MS         = 4000UL; // Thu noi lai EMQX moi 4s
constexpr uint32_t MQTT_HEARTBEAT_MS     = 1500UL; // Day heartbeat /status dinh ky 1.5s (+ day tuc thi khi doi trang thai!)
constexpr uint32_t WIFI_RETRY_MS         = 14000UL;
constexpr uint32_t WIFI_CONNECT_GUARD_MS = 10000UL; // Giu yen 10s cho WiFi.begin() ket noi
constexpr uint32_t LOADING_100_HOLD_MS   = 700UL;  // Giu man hinh LOADING 100% 0.7s cho ro rang
constexpr uint32_t CONNECTED_BANNER_MS   = 2000UL; // Sau 100% hien "KET NOI THANH CONG" 2.0s roi chuyen ve 0/4 XE

// 3. GIAO THUC ESP-NOW v2 (DONG BO 100% VOI ESP32 SLAVE esp32/esp_slave)
constexpr uint8_t SEPCS_ESPNOW_MAGIC[4] = {'S', 'P', 'E', 'N'};
constexpr uint8_t SEPCS_ESPNOW_VER      = 3;
constexpr uint8_t SEPCS_MSG_STATUS      = 0x01; // Slave (ESP32) -> Master (ESP8266)
constexpr uint8_t SEPCS_MSG_PING        = 0x02; // Master (ESP8266) -> Slave (ESP32)
constexpr uint8_t SEPCS_MSG_CMD         = 0x03; // Master (ESP8266) -> Slave (ESP32): Lenh /control tu Web

struct __attribute__((packed)) SepcsEspNowPing {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_PING
    uint8_t  channel;
    uint8_t  displayType;
    uint32_t seq;
    uint8_t  masterFlags;  // bit0=masterWifiOk, bit1=masterMqttOk
    uint8_t  checksum;
};

struct __attribute__((packed)) SepcsEspNowCmd {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_CMD
    uint32_t seq;
    uint8_t  jsonLen;      // <= 200
    char     jsonBody[200];
    uint8_t  checksum;
};

struct __attribute__((packed)) SepcsSlotCompact {
    uint8_t  flags;            // bit0=occupied, bit1=charging, bit2=alignBlocked, bit3=tempFault, bit4=tempOk, bit5=ultraOk, bit6=occludedBlocked, bit7=tempActive
    uint8_t  flags2;           // bit0..1=alignCode(0=NONE,1=ALIGNED,2=TILTED,3=MISALIGNED), bit2..3=cableCode(0=NONE,1=IN_SLOT,2=CONNECTED), bit4=ultraOor, bit5=chargeFull, bit6..7=targetSoc(0=100%,1=80%,2=90%)
    int16_t  tempX10;          // Nhiet do x10 (-999 = N/A)
    int16_t  rorX100;          // Toc do tang nhiet RoR x100 C/s (vd 50 = +0.50 C/s)
    uint16_t distMm;           // Khoang cach mm (0xFFFF = OOR / loi)
    uint8_t  confirmSec;       // bit0..5 = 0..15 giay, bit6..7 = ly do ngat sac (0=khong,1=MANUAL,2=UNPLUG,3=RELAY)
    uint8_t  confirmTargetSec; // 3 (Camera + sieu am) hoac 15 (chi sieu am)
    uint8_t  chargePct;        // 0..100 PWM
    uint8_t  socPct;           // 0..100 SoC mo phong (255 = khong co phien)
};

struct __attribute__((packed)) SepcsEspNowStatus {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_STATUS
    uint8_t  wifiChannel;
    uint32_t seq;
    char bootId[33];
    uint64_t lastCommandSeq;
    uint8_t  priorityNum;  // 0..5
    uint8_t  fsmCode;      // 0=NORMAL, 1=WARNING, 2=TRIPPED, 3=FAULT, 4=STOPPED
    uint8_t  parkedCount;  // 0..4
    uint8_t  systemFlags;  // bit0=emergency, bit1=safeForReset, bit2=relayClosed, bit3=barrierOpen, bit4=buzzerOn, bit5=camOnline, bit6=camOccluded, bit7=edgePaired
    uint8_t  netFlags;     // bit0=slaveWifiOk, bit1=slaveMqttOk, bit2=anyTempActive, bit3=gasOk, bit4-7=tripSources
    int16_t  maxTempX10;   // Max temp x10 (-999 = N/A)
    uint16_t gasAdc;       // 0..3700
    uint8_t  gasPct;       // 0..100
    uint8_t  fanPct;       // 0..100
    uint16_t resetWaitMs;  // 0..5000
    uint8_t  ipOctets[4];  // ESP32 Slave localIp
    uint8_t  webIpOctets[4]; // PC LAN IP chay Web App (:3001)
    SepcsSlotCompact slots[4];
    uint8_t  checksum;
};

static uint8_t calcSepcsEspNowChecksum(const uint8_t* buf, size_t len) {
    uint8_t c = 0xA5;
    for (size_t i = 0; i < len; i++) {
        c ^= buf[i];
        c = (uint8_t)((c << 1) | (c >> 7));
    }
    return c;
}

// 4. MAN HINH I2C TIET KIEM RAM (PAGE BUFFER _1_ CHO BEARSSL TLS!)
enum DisplayKind : uint8_t {
    DISP_NONE         = 0,
    DISP_OLED_SH1106  = 1,
    DISP_OLED_SSD1306 = 2,
    DISP_LCD_1602     = 3
};

// Dung page buffer (_1_: chi ton 128 byte RAM thay vi 2048 byte!) de danh tron RAM cho BearSSL TLS EMQX!
U8G2_SSD1306_128X64_NONAME_1_HW_I2C oledSsd1306(U8G2_R0, U8X8_PIN_NONE, PIN_I2C_SCL_DEFAULT, PIN_I2C_SDA_DEFAULT);
U8G2_SH1106_128X64_NONAME_1_HW_I2C  oledSh1106(U8G2_R0, U8X8_PIN_NONE, PIN_I2C_SCL_DEFAULT, PIN_I2C_SDA_DEFAULT);
U8G2*       activeOled     = &oledSsd1306;
DisplayKind displayKind    = DISP_NONE;
uint8_t     displayAddr    = 0x00;
uint8_t     activeSdaPin   = PIN_I2C_SDA_DEFAULT;
uint8_t     activeSclPin   = PIN_I2C_SCL_DEFAULT;
bool        preferSsd1306  = true;  // Mac dinh SSD1306/1315 (bat 0x8D 0x14 -> sang ca 0.96" & 1.3"); go "SH1106" neu can
bool        oledFlipped180 = true; // Mac dinh 0 do; go "FLIP" neu can dao 180 do

class SimpleLcdI2c {
public:
    uint8_t addr = 0x27;
    uint8_t backlight = 0x08;
    char prevLine0[17] = {0};
    char prevLine1[17] = {0};

    void begin(uint8_t i2cAddr) {
        addr = i2cAddr;
        memset(prevLine0, 0, sizeof(prevLine0));
        memset(prevLine1, 0, sizeof(prevLine1));
        delay(50);
        expanderWrite(0x00);
        delay(10);
        write4Bits(0x30); delayMicroseconds(4500);
        write4Bits(0x30); delayMicroseconds(4500);
        write4Bits(0x30); delayMicroseconds(150);
        write4Bits(0x20);
        command(0x28);
        command(0x0C);
        command(0x06);
        command(0x01);
        delay(2);
    }

    void printLines(const char* l0, const char* l1) {
        char b0[17], b1[17];
        snprintf(b0, sizeof(b0), "%-16.16s", l0 ? l0 : "");
        snprintf(b1, sizeof(b1), "%-16.16s", l1 ? l1 : "");
        if (strcmp(b0, prevLine0) != 0) {
            setCursor(0, 0);
            for (int i = 0; i < 16; i++) writeChar((uint8_t)b0[i]);
            memcpy(prevLine0, b0, sizeof(b0));
        }
        if (strcmp(b1, prevLine1) != 0) {
            setCursor(0, 1);
            for (int i = 0; i < 16; i++) writeChar((uint8_t)b1[i]);
            memcpy(prevLine1, b1, sizeof(b1));
        }
    }

private:
    void expanderWrite(uint8_t data) {
        Wire.beginTransmission(addr);
        Wire.write(data | backlight);
        Wire.endTransmission();
    }
    void pulseEnable(uint8_t data) {
        expanderWrite(data | 0x04);
        delayMicroseconds(1);
        expanderWrite(data & ~0x04);
        delayMicroseconds(45);
    }
    void write4Bits(uint8_t val) {
        expanderWrite(val);
        pulseEnable(val);
    }
    void sendByte(uint8_t val, uint8_t mode) {
        write4Bits((val & 0xF0) | mode);
        write4Bits(((val << 4) & 0xF0) | mode);
    }
    void command(uint8_t cmd) { sendByte(cmd, 0x00); }
    void writeChar(uint8_t ch) { sendByte(ch, 0x01); }
    void setCursor(uint8_t col, uint8_t row) {
        static const uint8_t rowOffsets[2] = {0x00, 0x40};
        command(0x80 | (col + rowOffsets[row & 1]));
    }
};

SimpleLcdI2c lcd1602;

// 5. TRANG THAI ESP-NOW + WI-FI + EMQX MQTT
uint8_t ESPNOW_BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

volatile bool      rxPacketPending = false;
SepcsEspNowStatus  rxStagingPkt    = {};
uint8_t            rxStagingMac[6] = {0};

bool               espNowReady     = false;
bool               hasValidData    = false;
bool               espNowLocked    = false;
bool               everConnected   = false;
uint8_t            currentChannel  = 1;
uint8_t            esp32PeerMac[6] = {0};
SepcsEspNowStatus  liveStatus      = {};

uint32_t           rxCount         = 0;
uint32_t           rxBadCount      = 0;
uint32_t           txPingCount     = 0;
uint32_t           txCmdCount      = 0;
uint32_t           txOkCount       = 0;
uint32_t           txFailCount     = 0;
uint32_t           mqttPubCount    = 0;
uint32_t           mqttPubFailCount = 0;
int                lastPubBytes    = 0;
bool               unicastPeerVerified = false;
static char        mqttPubBuf[3000];   // JSON /status toi da 2998 B (do 20/12: het cong suat 2156 B, gioi han tren 2520 B); goi MQTT = 27 B + JSON <= 3072 (PubSubClient)
unsigned long      lastValidRxMs   = 0;
unsigned long      loading100UntilMs      = 0;
unsigned long      connectedBannerUntilMs = 0;
unsigned long      lastPingMs      = 0;
unsigned long      lastDisplayMs   = 0;
unsigned long      lastI2cRetryMs  = 0;
unsigned long      lastSerialLogMs = 0;
unsigned long      lastMqttTryMs   = 0;
unsigned long      lastMqttPubMs   = 0;
unsigned long      lastWifiTryMs   = 0;
unsigned long      ledBlinkUntilMs = 0;
bool               lastBtnState    = HIGH;
unsigned long      lastBtnChangeMs = 0;
uint32_t           lastPubSigHash  = 0;
uint8_t            loadingPctDisplay = 0;
uint8_t            loadingPctTarget  = 15;
bool               wifiConnectingNow = false;
char               bootStageText[28] = "Khoi dong Master...";

#if MQTT_USE_TLS
BearSSL::WiFiClientSecure mqttNet;
#else
WiFiClient mqttNet;                  // TCP thuong toi Mosquitto trong mang hotspot (tiet kiem ~20KB RAM so voi BearSSL)
#endif
PubSubClient mqtt(mqttNet);
char mqttBrokerText[40] = "";        // Broker dang dung (hien Serial / INFO)

