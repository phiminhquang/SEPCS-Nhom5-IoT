/**
 * =========================================================================================
 * SEPCS — BAN MO PHONG WOKWI (firmware/demo/demo.ino)
 * HE THONG BAI XE & TRAM SAC THONG MINH CHUAN PCCC EV (P0 -> P5) — EMQX CLOUD + SUPABASE
 * =========================================================================================
 * Danh rieng cho moi truong mo phong Wokwi (khop 100% voi firmware/demo/diagram.json):
 *   - Wi-Fi mac dinh: Wokwi-GUEST (khong mat khau)
 *   - HC-SR04: TRIG chung D12 | 4x ECHO: D14 (A01), D27 (A02), D26 (A03), D25 (A04)
 *   - DS18B20: 4 cam bien OneWire tren D15 (ROM Wokwi 00..01 -> 00..04)
 *   - MQ-135 : AO -> D34 (ADC 12-bit 0..4095, nguong chay >= 3900 ADC)
 *   - Relay  : D2 (Active-HIGH: HIGH dong, LOW ngat)
 *   - 4 Tru  : PWM rieng D5 (A01), D18 (A02), D19 (A03), D21 (A04) (Active-LOW LED + SW gat)
 *   - Quat   : PWM D4 (LEDC 5kHz 8-bit, 5 muc 0/25/50/75/100%)
 *   - Barie  : Servo D13 (0 do = MO thoat hiem, 90 do = DONG)
 *   - Coi    : D33 (Active-HIGH tren Wokwi: HIGH keu, LOW tat)
 *
 * Luu y: De nap mach ESP32 trien khai thuc te, su dung ban firmware/esp32/esp_slave/esp_slave.ino.
 *
 * Thu vien can co (firmware/demo/libraries.txt):
 *   - PubSubClient
 *   - OneWire
 *   - DallasTemperature
 *   - ESP32Servo
 */

#include <Arduino.h>
#include <esp_system.h>
#include <esp_random.h>
#include <stdlib.h>
#include "CommandProtocol.h"
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <PubSubClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <ESP32Servo.h>

SepcsCommandProtocol sepcsCommands;
uint32_t sepcsDeviceSeq = 0;
const char* sepcsHighestText() { static char text[24]; snprintf(text,sizeof(text),"%llu",(unsigned long long)sepcsCommands.highest); return text; }
void ensureSepcsIdentity() {
    if (sepcsCommands.boot[0]) return;
    snprintf(sepcsCommands.boot, sizeof(sepcsCommands.boot), "%08lx%08lx%08lx%08lx",
        (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random());
}

// 1. CAU HINH WI-FI (WOKWI)
const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASS = "";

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

// 2. CAU HINH EMQX CLOUD (MQTT TLS :8883)
#define ENABLE_EMQX_MQTT        1      // 1 = Bat ket noi EMQX Cloud realtime
const char*    MQTT_HOST      = "m116b616.ala.asia-southeast1.emqxsl.com";
const uint16_t MQTT_PORT      = 8883;
const char*    MQTT_USER      = "sepcs_device";
const char*    MQTT_PASS      = SEPCS_SECRET_MQTT_PASS;
const char*    MQTT_PREFIX    = "sepcs/v1/lot1";

// 3. CAU HINH SUPABASE DATABASE (24/7)
#define ENABLE_SUPABASE_PUSH    1      // 1 = Tu dong luu DB 24/7 khi khong co Hub PC
const char* SUPABASE_URL      = "https://sqadoiwublxjkuuubyku.supabase.co";
const char* SUPABASE_API_KEY  = SEPCS_SECRET_SUPABASE_API_KEY;

// 4. SO DO CHAN PHAN CUNG MO PHONG WOKWI (diagram.json)
#define PIN_TRIG_COMMON         12
const uint8_t PIN_ECHO[4]     = {14, 27, 26, 25}; // A01 (D14), A02 (D27), A03 (D26), A04 (D25)

#define PIN_ONEWIRE_DATA        15
#define PIN_GAS_AOUT            34
#define PIN_SERVO_BARRIER       13
#define PIN_FAN_PWM             4
#define PIN_MASTER_RELAY        2
#define PIN_BUZZER              33

const uint8_t PIN_CHARGER[4]  = {5, 18, 19, 21};  // 4 kenh PWM sac rieng tung o (Active-LOW LED)
const char*   SLOT_IDS[4]     = {"A01", "A02", "A03", "A04"};

#define RELAY_CLOSED            HIGH // Active-HIGH: DONG RELAY (LED1 sang do)
#define RELAY_TRIPPED           LOW  // Active-HIGH: NGAT RELAY (LED1 tat)

#define BUZZER_ACTIVE_LEVEL     HIGH // Coi Wokwi: HIGH keu, LOW tat
#define BUZZER_IDLE_LEVEL       LOW

#define BARRIER_CLOSED_ANGLE    90   // 90 do: Can GAP XUONG (DONG)
#define BARRIER_OPEN_ANGLE      0    // 0 do:  Can DUNG DUNG (MO thoat hiem)

// 5. NGUONG AN TOAN PCCC, BO LOC HC-SR04 & CHU KY
#define DIST_PARKED_LIMIT       5.0f   // <= 5 cm duy tri lien tuc 30 giay -> xac nhan CO XE
#define DIST_EMPTY_LIMIT        10.0f  // >= 10 cm duy tri lien tuc 3 giay -> xac nhan TRONG (hysteresis)
#define TEMP_WARN_LIMIT         40.0f  // >= 40C: Giam toc sac 50%, quat toi thieu 50%
#define TEMP_HIGH_LIMIT         50.0f  // >= 50C: Quat toi thieu 75%
#define TEMP_DANGER_LIMIT       60.0f  // >= 60C: Ngat khan PCCC, quat 100%
#define ROR_LIMIT               0.5f   // >= 0.5 C/s: Ngat khan PCCC
#define GAS_ADC_MAX             4095   // Thanh truot MQ-135 tren Wokwi: 0..4095 ADC
#define GAS_WARN_PCT            40     // >= 40%: Quat toi thieu 50%
#define GAS_HIGH_PCT            70     // >= 70%: Quat toi thieu 75%
#define GAS_FIRE_LIMIT          3900   // >= 3900 ADC (~95%): Ngat khan PCCC

constexpr int      DEFAULT_FAN_PCT      = 25;      // 5 muc quat: 0 / 25 / 50 / 75 / 100% (mac dinh 25%)
constexpr uint32_t PARK_CONFIRM_MS      = 10000UL; // Duy tri <= 5 cm lien tuc 10s moi xac nhan CO XE
constexpr uint32_t EMPTY_CONFIRM_MS     = 3000UL;  // Duy tri >= 10 cm lien tuc 3s moi xac nhan ROI BAI
constexpr uint32_t CYCLE_INTERVAL_MS    = 1000UL;  // Quet cam bien & dieu khien moi 1s
constexpr uint32_t DS18B20_CONV_MS      = 780UL;   // Thoi gian chuyen doi 12-bit DS18B20 (non-blocking)
constexpr uint32_t MQTT_PUB_INTERVAL_MS = 1000UL;  // Day telemetry EMQX moi 1s
constexpr uint32_t SUPABASE_INTERVAL_MS = 15000UL; // Luu lich su Supabase moi 15s (tu nhuong Hub khi Hub online)
constexpr uint32_t MQTT_RETRY_MS        = 5000UL;  // Thu noi lai EMQX moi 5s neu rot mang

// 6. DOI TUONG & BIEN TRANG THAI
OneWire oneWire(PIN_ONEWIRE_DATA);
DallasTemperature tempSensors(&oneWire);
Servo barrierServo;

WiFiClientSecure mqttNet;
PubSubClient mqtt(mqttNet);

DeviceAddress slotAddresses[4];
int           slotToIndex[4]       = {2, 1, 3, 0};
bool          sensorMapped[4]      = {false, false, false, false};
bool          chargerPwmAttached[4]= {false, false, false, false};

float distances[4]                 = {400.0f, 400.0f, 400.0f, 400.0f};
float ultraHist[4][3]              = {{400.0f,400.0f,400.0f},{400.0f,400.0f,400.0f},{400.0f,400.0f,400.0f},{400.0f,400.0f,400.0f}};
uint8_t ultraHistIdx[4]            = {0, 0, 0, 0};
uint8_t ultraHistCount[4]          = {0, 0, 0, 0};
unsigned long parkHoldStartMs[4]   = {0, 0, 0, 0};
unsigned long parkDropStartMs[4]   = {0, 0, 0, 0};
unsigned long emptyHoldStartMs[4]  = {0, 0, 0, 0};
uint16_t parkConfirmSec[4]         = {0, 0, 0, 0};
bool  isOccupied[4]                = {false, false, false, false};
float temperatures[4]              = {22.0f, 22.0f, 22.0f, 22.0f};
float prevTemps[4]                 = {22.0f, 22.0f, 22.0f, 22.0f};
float tempRates[4]                 = {0.0f, 0.0f, 0.0f, 0.0f};
bool  tempProbeActive[4]           = {false, false, false, false};
bool  wasProbeActive[4]            = {false, false, false, false};
bool  slotTempFault[4]             = {false, false, false, false};
uint8_t tempBadStreak[4]           = {0, 0, 0, 0};
uint8_t tempGoodStreak[4]          = {0, 0, 0, 0};
uint8_t rorSpikeStreak[4]          = {0, 0, 0, 0};
unsigned long lastSlotTempMs[4]    = {0, 0, 0, 0};
int   chargingPower[4]             = {0, 0, 0, 0};
bool  slotChargeAllowed[4]         = {true, true, true, true};
bool  slotApprovedForCharge[4]     = {false, false, false, false};
bool  camLinkOnline                = false;
unsigned long lastCamSyncMs        = 0;
bool  hasCamOccupiedField          = false;
bool  camOccupied[4]               = {false, false, false, false};
bool  camCableConnected[4]         = {false, false, false, false};
bool  camAligned[4]                = {true, true, true, true};
uint8_t camAlignCode[4]            = {0, 0, 0, 0};
uint8_t camCableCode[4]            = {0, 0, 0, 0};
bool  camOccluded                  = false;
bool  camPcccAlarm                 = false;

int   gasValue                     = 0;
int   gasPct                       = 0;
float maxTempC                     = 22.0f;
bool  anyTempProbeActive           = false;
int   parkedCount                  = 0;
int   faultedSlotCount             = 0;
bool  anyCarParked                 = false;
bool  warmOverheat                 = false;
bool  sensorEmergency              = false;
bool  p0SafetyLatched              = false;
unsigned long safeBelowSinceMs     = 0;
bool  safeForResetNow              = false;
unsigned long resetWaitRemainMs    = 0;
bool  manualEmergency              = false;
bool  systemStopped                = false;
bool  isEmergency                  = false;
bool  manualBarrierOpen            = false;
bool  manualBuzzerOn               = false;
int   manualFanLevel               = -1;
int   effectiveFanPct              = DEFAULT_FAN_PCT;
bool  relayCurrentlyClosed         = false;
bool  buzzerCurrentlyOn            = false;

String currentFsmState             = "NORMAL";
String prevFsmState                = "NORMAL";
String activePriorityLevel         = "P5";
String activePriorityReason        = "Standby Zero-Power (0/4 xe - Ngat Relay D2)";

bool          tempConversionPending = false;
unsigned long tempConversionStartMs = 0;
unsigned long lastTempReadMs        = 0;
unsigned long lastCycleMs           = 0;
unsigned long lastMqttPubMs         = 0;
unsigned long lastMqttTryMs         = 0;
unsigned long lastSupabaseMs        = 0;
unsigned long lastWifiTryMs         = 0;

// 7. DIEU KHIEN CONG SUAT SAC 4 KENH PWM, QUAT & COI
void setBuzzerOutput(bool on) {
    buzzerCurrentlyOn = on;
    digitalWrite(PIN_BUZZER, on ? BUZZER_ACTIVE_LEVEL : BUZZER_IDLE_LEVEL);
}

void setChargerPower(uint8_t slot, uint8_t powerPercent) {
    if (slot >= 4) return;
    chargingPower[slot] = powerPercent;
    uint8_t pin = PIN_CHARGER[slot];

    if (powerPercent == 0) {
        if (chargerPwmAttached[slot]) {
            #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                ledcDetach(pin);
            #else
                ledcDetachPin(pin);
            #endif
            chargerPwmAttached[slot] = false;
        }
        pinMode(pin, OUTPUT);
        digitalWrite(pin, HIGH); // Active-LOW LED: HIGH = tat
    } else if (powerPercent >= 100) {
        if (chargerPwmAttached[slot]) {
            #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                ledcDetach(pin);
            #else
                ledcDetachPin(pin);
            #endif
            chargerPwmAttached[slot] = false;
        }
        pinMode(pin, OUTPUT);
        digitalWrite(pin, LOW);  // Active-LOW LED: LOW = sang 100%
    } else {
        const int duty = 255 - ((constrain((int)powerPercent, 1, 99) * 255) / 100);
        #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
            if (!chargerPwmAttached[slot]) {
                ledcAttach(pin, 5000, 8);
                chargerPwmAttached[slot] = true;
            }
            ledcWrite(pin, duty); // Active-LOW PWM duty
        #else
            const uint8_t ch = 4 + slot;
            if (!chargerPwmAttached[slot]) {
                ledcSetup(ch, 5000, 8);
                ledcAttachPin(pin, ch);
                chargerPwmAttached[slot] = true;
            }
            ledcWrite(ch, duty);
        #endif
    }
}

void writeFanPwm(int pct) {
    pct = constrain(pct, 0, 100);
    effectiveFanPct = pct;
    const int duty = (pct * 255) / 100;
    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcWrite(PIN_FAN_PWM, duty);
    #else
        ledcWrite(8, duty);
    #endif
}

int getSafetyMinFanPct() {
    if (isEmergency) return 100;
    if ((anyTempProbeActive && maxTempC >= TEMP_HIGH_LIMIT) || gasPct >= GAS_HIGH_PCT) return 75;
    if (warmOverheat || gasPct >= GAS_WARN_PCT) return 50;
    return 0;
}

int computeEffectiveFanPct() {
    const int safetyMin = getSafetyMinFanPct();
    const int target    = (manualFanLevel >= 0) ? manualFanLevel : DEFAULT_FAN_PCT;
    return max(safetyMin, target);
}

// P2: CONG DUYET TRUOC KHI SAC (SENSOR FUSION + FAIL-SAFE)
void evaluateSlotApprovals() {
    for (int i = 0; i < 4; i++) {
        if (!isOccupied[i] || !slotChargeAllowed[i] || slotTempFault[i] || systemStopped || isEmergency) {
            slotApprovedForCharge[i] = false;
            continue;
        }
        if (camLinkOnline) {
            if (camOccluded) {
                // Fail-Safe: giu nguyen xe dang sac
                continue;
            }
            const bool camOccOk = hasCamOccupiedField ? camOccupied[i] : true;
            slotApprovedForCharge[i] = (camOccOk && camAligned[i] && camCableConnected[i]);
        } else {
            slotApprovedForCharge[i] = true;
        }
    }
}

bool isSlotAlignBlocked(int i) {
    if (i < 0 || i >= 4) return false;
    return camLinkOnline && !camOccluded && isOccupied[i] && !camAligned[i];
}

bool isSlotOccludedBlocked(int i) {
    if (i < 0 || i >= 4) return false;
    return camLinkOnline && camOccluded && isOccupied[i] && slotChargeAllowed[i] && !slotTempFault[i] && !slotApprovedForCharge[i];
}

bool isSlotWaitingCamera(int i) {
    if (i < 0 || i >= 4) return false;
    return camLinkOnline && !camOccluded && isOccupied[i] && slotChargeAllowed[i] && !slotTempFault[i]
           && !slotApprovedForCharge[i] && !isSlotAlignBlocked(i);
}

bool isSlotGunPlugged(int i) {
    if (i < 0 || i >= 4) return false;
    return slotApprovedForCharge[i];
}

// 8. BO PHAN XU UU TIEN P0 -> P5 & CO CAU CHAP HANH
void applyOutputs() {
    isEmergency = sensorEmergency || p0SafetyLatched || manualEmergency;
    evaluateSlotApprovals();

    faultedSlotCount = 0;
    String faultedList = "";
    for (int i = 0; i < 4; i++) {
        if (slotTempFault[i]) {
            faultedSlotCount++;
            if (faultedList.length() > 0) faultedList += ",";
            faultedList += SLOT_IDS[i];
        }
    }

    // TANG P0 (CAO NHAT): PCCC KHAN CAP CUC BO
    if (isEmergency) {
        currentFsmState = "TRIPPED";
        activePriorityLevel = "P0";
        if (gasValue >= GAS_FIRE_LIMIT) {
            activePriorityReason = String("PCCC: Khi gas >= 95% (") + String(gasValue) + " ADC)";
        } else if (sensorEmergency || p0SafetyLatched) {
            activePriorityReason = "PCCC: Qua nhiet >= 60C / RoR >= 0.5C/s hoac Khi gas nguy hiem (Da chot khoa)";
        } else if (camPcccAlarm) {
            activePriorityReason = "PCCC: Canh bao chay/khoi tu Camera AI";
        } else {
            activePriorityReason = "PCCC: Ngat khan cap thu cong tu Web SEPCS";
        }

        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED); // Cat Relay tong D2
        for (int i = 0; i < 4; i++) {
            slotApprovedForCharge[i] = false;
            setChargerPower(i, 0);
        }

        barrierServo.write(BARRIER_OPEN_ANGLE);        // Khoa cuong buc MO thoat hiem (0 do)
        writeFanPwm(100);                              // Quat 100% tong khoi
        setBuzzerOutput(true);
        return;
    }

    // TANG P1: KHOA AN TOAN (STOPPED) HOAC LOI CAM BIEN (FAULT)
    if (systemStopped) {
        currentFsmState = "STOPPED";
        activePriorityLevel = "P1";
        activePriorityReason = "Khoa an toan sau Reset - Cho lenh Kich hoat (Arm)";
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
        for (int i = 0; i < 4; i++) {
            slotApprovedForCharge[i] = false;
            setChargerPower(i, 0);
        }
        barrierServo.write(manualBarrierOpen ? BARRIER_OPEN_ANGLE : BARRIER_CLOSED_ANGLE);
        writeFanPwm(computeEffectiveFanPct());
        setBuzzerOutput(manualBuzzerOn);
        return;
    }

    if (faultedSlotCount >= 4) {
        currentFsmState = "FAULT";
        activePriorityLevel = "P1";
        activePriorityReason = "Loi cam bien nhiet 4/4 o - Ngat toan bai";
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
        for (int i = 0; i < 4; i++) setChargerPower(i, 0);
        barrierServo.write(manualBarrierOpen ? BARRIER_OPEN_ANGLE : BARRIER_CLOSED_ANGLE);
        writeFanPwm(computeEffectiveFanPct());
        setBuzzerOutput(manualBuzzerOn);
        return;
    }

    // TANG P2 -> P5: VAN HANH, CONG DUYET SAC, DIEU TIET NHIET/KHI, THU CONG
    if (faultedSlotCount > 0) {
        currentFsmState = "FAULT";
    } else if (warmOverheat || gasPct >= GAS_WARN_PCT) {
        currentFsmState = "WARNING";
    } else {
        currentFsmState = "NORMAL";
    }

    setBuzzerOutput(manualBuzzerOn);

    if (anyCarParked) {
        relayCurrentlyClosed = true;
        digitalWrite(PIN_MASTER_RELAY, RELAY_CLOSED);
    } else {
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
    }

    barrierServo.write(manualBarrierOpen ? BARRIER_OPEN_ANGLE : BARRIER_CLOSED_ANGLE);
    writeFanPwm(computeEffectiveFanPct());

    String alignBlockedList = "";
    String occludedBlockedList = "";
    String waitingCamList = "";
    String confirming30sList = "";
    bool anySlotManualStop = false;

    for (int i = 0; i < 4; i++) {
        if (!slotChargeAllowed[i]) anySlotManualStop = true;
        if (isSlotAlignBlocked(i)) {
            if (alignBlockedList.length() > 0) alignBlockedList += ",";
            alignBlockedList += SLOT_IDS[i];
        }
        if (isSlotOccludedBlocked(i)) {
            if (occludedBlockedList.length() > 0) occludedBlockedList += ",";
            occludedBlockedList += SLOT_IDS[i];
        }
        if (isSlotWaitingCamera(i)) {
            if (waitingCamList.length() > 0) waitingCamList += ",";
            waitingCamList += SLOT_IDS[i];
        }
        if (!isOccupied[i] && parkHoldStartMs[i] > 0) {
            if (confirming30sList.length() > 0) confirming30sList += ",";
            confirming30sList += String(SLOT_IDS[i]) + "(" + String(parkConfirmSec[i]) + "/10s)";
        }

        if (isSlotGunPlugged(i)) {
            if ((tempProbeActive[i] && temperatures[i] >= TEMP_WARN_LIMIT) || gasPct >= GAS_WARN_PCT) {
                setChargerPower(i, 50);
            } else {
                setChargerPower(i, 100);
            }
        } else {
            setChargerPower(i, 0);
        }
    }

    if (faultedSlotCount > 0) {
        activePriorityLevel = "P1";
        activePriorityReason = "Loi cam bien nhiet tai " + faultedList + " (khoa rieng o loi)";
    } else if (alignBlockedList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Tu choi cap sac " + alignBlockedList + " do do lech/cheo";
    } else if (occludedBlockedList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Camera bi che (Fail-Safe) - Chan cap sac moi tai " + occludedBlockedList;
    } else if (waitingCamList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Cho dong thuan Camera AI (xe/day) tai " + waitingCamList;
    } else if (confirming30sList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Dang xac nhan HC-SR04 <= 5cm du 10s: " + confirming30sList;
    } else if (warmOverheat || gasPct >= GAS_WARN_PCT) {
        activePriorityLevel = "P3";
        activePriorityReason = String("Dieu tiet nhiet/khi: Giam toc sac 50%, khoa san quat >= ") + String(getSafetyMinFanPct()) + "%";
    } else if (manualBarrierOpen || manualBuzzerOn || manualFanLevel >= 0 || anySlotManualStop) {
        activePriorityLevel = "P4";
        activePriorityReason = "Dang chay lenh dieu khien thu cong (Web SEPCS / Serial)";
    } else {
        activePriorityLevel = "P5";
        activePriorityReason = anyCarParked
            ? (String("Van hanh binh thuong (Sac 100%, Quat ") + String(effectiveFanPct) + "%)")
            : String("Standby Zero-Power (0/4 xe - Ngat Relay D2)");
    }
}

// 9. BO DEM AN TOAN 5s & DONG GOI JSON TRANG THAI
String jsonEscape(const String& s) {
    String out;
    out.reserve(s.length() + 8);
    for (unsigned int i = 0; i < s.length(); i++) {
        char c = s[i];
        if (c == '\\' || c == '"') {
            out += '\\';
            out += c;
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else {
            out += c;
        }
    }
    return out;
}

void updateResetSafetyTimer() {
    const bool belowResetThresh = (!sensorEmergency && !camPcccAlarm && (!anyTempProbeActive || maxTempC < TEMP_WARN_LIMIT) && gasPct < GAS_WARN_PCT);
    if (belowResetThresh) {
        if (safeForResetNow) {
            resetWaitRemainMs = 0;
            return;
        }
        if (safeBelowSinceMs == 0) safeBelowSinceMs = millis();
        unsigned long elapsedSafe = millis() - safeBelowSinceMs;
        if (elapsedSafe >= 5000UL) {
            safeForResetNow = true;
            resetWaitRemainMs = 0;
        } else {
            safeForResetNow = false;
            resetWaitRemainMs = 5000UL - elapsedSafe;
        }
    } else {
        safeBelowSinceMs = 0;
        safeForResetNow = false;
        resetWaitRemainMs = 5000UL;
    }
}

String buildStatusJson() {
    updateResetSafetyTimer();
    const char* relayStr = isEmergency ? "TRIPPED" : (relayCurrentlyClosed ? "ON" : "OFF");
    const char* gateStr  = isEmergency ? "OPEN" : (manualBarrierOpen ? "OPEN" : "CLOSED");

    String j;
    j.reserve(1900);
    j += "{\"board\":\"ESP32\",";
    ensureSepcsIdentity();
    j += "\"protocolVersion\":3,\"deviceBootId\":\"" + String(sepcsCommands.boot) + "\",\"deviceSeq\":" + String(++sepcsDeviceSeq) + ",\"lastCommandSeq\":" + String(sepcsHighestText()) + ",";
    j += "\"profile\":\"WOKWI_DEMO\",";
    j += "\"uptime_ms\":" + String(millis()) + ",";
    j += "\"adc_max\":" + String(GAS_ADC_MAX) + ",";
    j += "\"temperature\":" + (anyTempProbeActive ? String(maxTempC, 1) : String("null")) + ",";
    j += "\"temp_ok\":" + String(faultedSlotCount == 0 ? "true" : "false") + ",";
    j += "\"gas_adc\":" + String(gasValue) + ",";
    j += "\"gas_pct\":" + String(gasPct) + ",";
    j += "\"gas_ok\":true,";
    j += "\"parked_count\":" + String(parkedCount) + ",";
    j += "\"camFusion\":" + String(camLinkOnline ? "true" : "false") + ",";
    j += "\"camOccluded\":" + String(camOccluded ? "true" : "false") + ",";
    j += "\"state\":\"" + currentFsmState + "\",";
    j += "\"priorityLevel\":\"" + activePriorityLevel + "\",";
    j += "\"priorityReason\":\"" + jsonEscape(activePriorityReason) + "\",";
    j += "\"latched\":" + String(isEmergency ? "true" : "false") + ",";
    j += "\"safe_for_reset\":" + String(safeForResetNow ? "true" : "false") + ",";
    j += "\"reset_wait_ms\":" + String(resetWaitRemainMs) + ",";
    j += "\"actuators\":{";
    j += "\"relay\":\"" + String(relayStr) + "\",";
    j += "\"fanLevel\":" + String(effectiveFanPct) + ",";
    j += "\"buzzer\":\"" + String(buzzerCurrentlyOn ? "ON" : "OFF") + "\",";
    j += "\"gate\":\"" + String(gateStr) + "\"},";
    j += "\"slots\":[";
    for (int i = 0; i < 4; i++) {
        if (i > 0) j += ",";
        const char* st = !isOccupied[i] ? "EMPTY" : (chargingPower[i] > 0 ? "CHARGING" : "PARKED");
        const char* cb = "NONE";
        if (isOccupied[i] && chargingPower[i] > 0) {
            cb = "CONNECTED";
        } else if (camLinkOnline && !camOccluded) {
            if (camCableCode[i] == 2 || camCableConnected[i]) cb = "CONNECTED";
            else if (camCableCode[i] == 1) cb = "IN_SLOT_UNPLUGGED";
        }
        const char* al = "NONE";
        if (isOccupied[i] || (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])) {
            if (camLinkOnline && !camOccluded) {
                if (camAlignCode[i] == 2) al = "TILTED";
                else if (camAlignCode[i] == 3 || !camAligned[i]) al = "MISALIGNED";
                else al = "ALIGNED";
            } else {
                al = "ALIGNED";
            }
        }
        j += "{\"id\":\"" + String(SLOT_IDS[i]) + "\",";
        j += "\"occupied\":" + String(isOccupied[i] ? "true" : "false") + ",";
        j += "\"status\":\"" + String(st) + "\",";
        j += "\"alignment\":\"" + String(al) + "\",";
        j += "\"cable\":\"" + String(cb) + "\",";
        j += "\"tempActive\":" + String(tempProbeActive[i] ? "true" : "false") + ",";
        j += "\"tempC\":" + (tempProbeActive[i] ? String(temperatures[i], 1) : String("null")) + ",";
        j += "\"tempOk\":" + String(!slotTempFault[i] ? "true" : "false") + ",";
        j += "\"ror\":" + String(tempProbeActive[i] ? tempRates[i] : 0.0f, 2) + ",";
        j += "\"distCm\":" + String(distances[i], 1) + ",";
        j += "\"ultraOk\":true,";
        j += "\"confirmSec\":" + String(parkConfirmSec[i]) + ",";
        j += "\"confirmTargetSec\":" + String(PARK_CONFIRM_MS / 1000UL) + ",";
        j += "\"alignBlocked\":" + String(isSlotAlignBlocked(i) ? "true" : "false") + ",";
        j += "\"occludedBlocked\":" + String(isSlotOccludedBlocked(i) ? "true" : "false") + ",";
        j += "\"chargePower\":" + String(chargingPower[i]) + "}";
    }
    j += "]}";
    return j;
}

// 10. SUPABASE REST API (LUU LICH SU 24/7)
#if ENABLE_SUPABASE_PUSH
bool hasValidSupabaseConfig() {
    return (WiFi.status() == WL_CONNECTED &&
            strlen(SUPABASE_URL) >= 12 &&
            strlen(SUPABASE_API_KEY) >= 20 &&
            strncmp(SUPABASE_API_KEY, "YOUR_", 5) != 0);
}

void supabasePost(const char* table, const String& jsonBody) {
    if (!hasValidSupabaseConfig()) return;
    if (ESP.getFreeHeap() < 42000) {
        Serial.println("[SUPABASE] Bo qua dot ghi vi RAM dang thap.");
        return;
    }

    WiFiClientSecure sbNet;
    sbNet.setInsecure();
    HTTPClient http;
    String endpoint = String(SUPABASE_URL) + "/rest/v1/" + table;
    if (!http.begin(sbNet, endpoint)) return;

    http.setTimeout(3500);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("apikey", SUPABASE_API_KEY);
    if (strncmp(SUPABASE_API_KEY, "eyJ", 3) == 0) {
        http.addHeader("Authorization", String("Bearer ") + SUPABASE_API_KEY);
    }
    http.addHeader("Prefer", "return=minimal");

    int code = http.POST(jsonBody);
    if (code >= 200 && code < 300) {
        Serial.printf("[SUPABASE] Ghi %s OK (HTTP %d)\n", table, code);
    } else {
        Serial.printf("[SUPABASE] Loi ghi %s (HTTP %d)\n", table, code);
    }
    http.end();
}

void pushTelemetryToSupabase() {
    String rows;
    rows.reserve(900);
    rows += "[";
    for (int i = 0; i < 4; i++) {
        if (i > 0) rows += ",";
        const char* st = !isOccupied[i] ? "EMPTY" : (chargingPower[i] > 0 ? "CHARGING" : "PARKED");
        const char* cb = (isOccupied[i] && chargingPower[i] > 0) ? "CONNECTED" : "NONE";
        rows += "{\"lot_id\":\"lot1\",\"board\":\"ESP32\",";
        rows += "\"slot_id\":\"" + String(SLOT_IDS[i]) + "\",";
        rows += "\"occupancy\":\"" + String(st) + "\",";
        rows += "\"cable_state\":\"" + String(cb) + "\",";
        rows += "\"temp_c\":" + (tempProbeActive[i] ? String(temperatures[i], 1) : String("null")) + ",";
        rows += "\"gas_pct\":" + String(gasPct) + ",";
        rows += "\"dist_cm\":" + String(distances[i], 1) + ",";
        rows += "\"fan_pct\":" + String(effectiveFanPct) + ",";
        rows += "\"fsm_state\":\"" + currentFsmState + "\",";
        rows += "\"source\":\"WOKWI_DEMO\"}";
    }
    rows += "]";
    supabasePost("telemetry_logs", rows);
}

void pushSafetyEventToSupabase(const String& fromState, const String& toState, const String& note) {
    const char* sev = (toState == "TRIPPED") ? "CRITICAL" : (toState == "WARNING" ? "WARN" : "INFO");
    String body = "[{\"lot_id\":\"lot1\",\"slot_id\":\"ALL\",\"severity\":\"" + String(sev) + "\",";
    body += "\"event_type\":\"" + toState + "\",";
    body += "\"temp_c\":" + (anyTempProbeActive ? String(maxTempC, 1) : String("null")) + ",";
    body += "\"gas_pct\":" + String(gasPct) + ",";
    body += "\"message\":\"[WOKWI] " + jsonEscape(fromState + " -> " + toState + " (" + note + ")") + "\"}]";
    supabasePost("safety_events", body);
}
#endif

// 11. EMQX CLOUD MQTT (2 CHIEU REALTIME)
void publishStatusNow() {
    #if ENABLE_EMQX_MQTT
    if (mqtt.connected()) {
        String topic = String(MQTT_PREFIX) + "/status";
        mqtt.publish(topic.c_str(), buildStatusJson().c_str(), true);
    }
    #endif
}

int findJsonValueStart(const String& body, const char* key) {
    String needle = String("\"") + key + "\"";
    int from = 0;
    const int nLen = (int)body.length();
    while (from < nLen) {
        int idx = body.indexOf(needle, from);
        if (idx < 0) return -1;
        int p = idx + (int)needle.length();
        while (p < nLen && (body[p] == ' ' || body[p] == '\t' || body[p] == '\r' || body[p] == '\n')) p++;
        if (p < nLen && body[p] == ':') {
            p++;
            while (p < nLen && (body[p] == ' ' || body[p] == '\t' || body[p] == '\r' || body[p] == '\n')) p++;
            return p;
        }
        from = idx + (int)needle.length();
    }
    return -1;
}

bool parseJsonStringField(const String& body, const char* key, String& outVal) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '"') return false;
    p++;
    String res = "";
    while (p < nLen && body[p] != '"') {
        if (body[p] == '\\' && (p + 1) < nLen) p++;
        res += body[p++];
    }
    if (p >= nLen || body[p] != '"') return false;
    outVal = res;
    return true;
}

bool parseJsonIntField(const String& body, const char* key, int& outVal) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen) return false;
    bool neg = false;
    if (body[p] == '-') {
        neg = true;
        p++;
    }
    if (p >= nLen || !isDigit(body[p])) return false;
    long val = 0;
    while (p < nLen && isDigit(body[p])) {
        val = val * 10L + (body[p] - '0');
        p++;
    }
    outVal = (int)(neg ? -val : val);
    return true;
}

bool parseJsonBoolField(const String& body, const char* key, bool& outVal) {
    int p = findJsonValueStart(body, key);
    if (p < 0) return false;
    if (body.startsWith("true", p))  { outVal = true;  return true; }
    if (body.startsWith("false", p)) { outVal = false; return true; }
    return false;
}

bool parseBitArray4(const String& body, const char* key, bool out[4]) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '[') return false;
    p++;
    int s = 0;
    while (p < nLen && body[p] != ']' && s < 4) {
        if (body[p] == '1') {
            out[s++] = true;
        } else if (body[p] == '0') {
            out[s++] = false;
        } else if (body.startsWith("true", p)) {
            out[s++] = true;
            p += 3;
        } else if (body.startsWith("false", p)) {
            out[s++] = false;
            p += 4;
        }
        p++;
    }
    return (s == 4);
}

bool parseUintArray4(const String& body, const char* key, uint8_t out[4]) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '[') return false;
    p++;
    int s = 0;
    while (p < nLen && body[p] != ']' && s < 4) {
        while (p < nLen && !isDigit(body[p]) && body[p] != ']') p++;
        if (p >= nLen || body[p] == ']') break;
        unsigned int val = 0;
        while (p < nLen && isDigit(body[p])) {
            val = val * 10U + (unsigned int)(body[p] - '0');
            p++;
        }
        out[s++] = (uint8_t)min(val, 255U);
    }
    return (s == 4);
}

int parseSlotIndexFromJson(const String& body) {
    String sid = "";
    if (!parseJsonStringField(body, "slotId", sid)) {
        if (!parseJsonStringField(body, "slot", sid)) return -1;
    }
    sid.trim();
    sid.toUpperCase();
    if (sid == "A01" || sid == "S1") return 0;
    if (sid == "A02" || sid == "S2") return 1;
    if (sid == "A03" || sid == "S3") return 2;
    if (sid == "A04" || sid == "S4") return 3;
    return -1;
}

void sepcsPublishCommandAck(const String& id, uint64_t seq, const char* status) {
    ensureSepcsIdentity();
    char ack[201];
    snprintf(ack, sizeof(ack), "{\"protocolVersion\":3,\"commandId\":\"%s\",\"deviceBootId\":\"%s\",\"commandSeq\":%llu,\"status\":\"%s\"}", id.c_str(), sepcsCommands.boot, (unsigned long long)seq, status);
    #if ENABLE_EMQX_MQTT
    if (mqtt.connected()) mqtt.publish((String(MQTT_PREFIX) + "/ack").c_str(), ack, false);
    #endif
}
bool sepcsBeforeCommand(const String& body) {
    String id, target;
    const bool queryOnly=parseJsonStringField(body,"ackRequest",id);
    if (!queryOnly && !parseJsonStringField(body, "commandId", id)) return true;
    ensureSepcsIdentity(); parseJsonStringField(body, "targetBootId", target);
    int pos=findJsonValueStart(body, "commandSeq");
    uint64_t seq=pos>=0?strtoull(body.c_str()+pos, nullptr, 10):0;
    auto result=sepcsCommands.check(id.c_str(), target.c_str(), seq);
    if (result==SepcsCommandProtocol::NEW_COMMAND) return !queryOnly;
    if (result!=SepcsCommandProtocol::INVALID_COMMAND) sepcsPublishCommandAck(id,seq,
        result==SepcsCommandProtocol::DUPLICATE?"PROCESSED":result==SepcsCommandProtocol::BOOT_MISMATCH?"BOOT_MISMATCH":"STALE_COMMAND");
    return false;
}
void sepcsAfterCommand(const String& body) {
    String id; if (!parseJsonStringField(body, "commandId", id)) return;
    int pos=findJsonValueStart(body, "commandSeq"); uint64_t seq=pos>=0?strtoull(body.c_str()+pos,nullptr,10):0;
    sepcsCommands.remember(id.c_str(),seq); sepcsPublishCommandAck(id,seq,"PROCESSED");
}

void applyControlJson(const String& body) {
    if (!sepcsBeforeCommand(body)) return;
    updateResetSafetyTimer();

    // 1. Lenh PCCC khan cap (P0) / Reset -> Arm (P1)
    String actionVal = "";
    if (parseJsonStringField(body, "action", actionVal)) {
        actionVal.trim();
        actionVal.toLowerCase();
        if (actionVal == "emergency") {
            manualEmergency = true;
            systemStopped = false;
            safeBelowSinceMs = 0;
            safeForResetNow = false;
            resetWaitRemainMs = 5000UL;
            Serial.println("\n>> [EMQX][P0]: Kich hoat NGAT KHAN PCCC tu xa!");
        } else if (actionVal == "reset") {
            if (safeForResetNow) {
                p0SafetyLatched = false;
                manualEmergency = false;
                camPcccAlarm = false;
                systemStopped = true;
                manualBuzzerOn = false;
                manualFanLevel = -1;
                for (int i = 0; i < 4; i++) {
                    slotTempFault[i] = false;
                    tempBadStreak[i] = 0;
                    tempGoodStreak[i] = 0;
                }
                Serial.println("\n>> [EMQX][P1]: Da RESET khoa khan cap -> Cho lenh Kich hoat (Arm).");
            } else {
                Serial.printf("\n[EMQX][P0]: TU CHOI RESET! Can an toan (<40C & <40%% khi) lien tuc du 5s (con %lu ms)!\n", resetWaitRemainMs);
            }
        } else if (actionVal == "arm") {
            if (!sensorEmergency && !p0SafetyLatched && !manualEmergency && !camPcccAlarm) {
                systemStopped = false;
                manualBuzzerOn = false;
                manualFanLevel = -1;
                Serial.println("\n>> [EMQX][P1->P5]: Da KICH HOAT LAI (ARM) he thong sac.");
            }
        }
    }

    // 6 (som). Hop nhat 5 co tu Camera_Vision qua sepcs_cloud_hub.py
    const bool hasCamPacket = (
        findJsonValueStart(body, "camCable") >= 0 ||
        findJsonValueStart(body, "camOccupied") >= 0 ||
        findJsonValueStart(body, "camCableCode") >= 0 ||
        findJsonValueStart(body, "camAlignCode") >= 0 ||
        findJsonValueStart(body, "camOccluded") >= 0 ||
        findJsonValueStart(body, "camPccc") >= 0
    );
    if (hasCamPacket) {
        camLinkOnline = true;
        lastCamSyncMs = millis();

        bool parsedOccFlag = false;
        if (parseJsonBoolField(body, "camOccluded", parsedOccFlag)) {
            camOccluded = parsedOccFlag;
        } else if (findJsonValueStart(body, "camOccupied") >= 0 || findJsonValueStart(body, "camCable") >= 0) {
            camOccluded = false;
        }

        if (!camOccluded) {
            if (parseBitArray4(body, "camOccupied", camOccupied)) {
                hasCamOccupiedField = true;
            }
            if (parseBitArray4(body, "camCable", camCableConnected)) {
                for (int i = 0; i < 4; i++) {
                    camCableCode[i] = camCableConnected[i] ? 2 : 0;
                }
            }
            if (parseUintArray4(body, "camCableCode", camCableCode)) {
                for (int i = 0; i < 4; i++) {
                    camCableConnected[i] = (camCableCode[i] == 2);
                }
            }
            if (parseBitArray4(body, "camAligned", camAligned)) {
                for (int i = 0; i < 4; i++) {
                    camAlignCode[i] = camAligned[i] ? (camOccupied[i] ? 1 : 0) : 3;
                }
            }
            if (parseUintArray4(body, "camAlignCode", camAlignCode)) {
                for (int i = 0; i < 4; i++) {
                    camAligned[i] = (camAlignCode[i] != 2 && camAlignCode[i] != 3);
                }
            }
        }

        bool parsedPccc = false;
        if (parseJsonBoolField(body, "camPccc", parsedPccc)) {
            camPcccAlarm = parsedPccc;
        } else if (findJsonValueStart(body, "camOccupied") >= 0 || findJsonValueStart(body, "camCable") >= 0) {
            camPcccAlarm = false;
        }
        if (camPcccAlarm) {
            manualEmergency = true;
            safeBelowSinceMs = 0;
            safeForResetNow = false;
            resetWaitRemainMs = 5000UL;
        }
    }

    const bool emergencyNow = (sensorEmergency || p0SafetyLatched || manualEmergency || camPcccAlarm);

    // 2. Dieu khien Barie tu Web SEPCS
    String gateVal = "";
    if (parseJsonStringField(body, "gate", gateVal)) {
        gateVal.trim();
        gateVal.toUpperCase();
        if (gateVal == "OPEN") {
            if (emergencyNow) {
                Serial.println("\n[EMQX][P0]: Dang co chay! Barie bi KHOA CUONG BUC (Mo thoat hiem 0 do)!");
            } else {
                manualBarrierOpen = true;
                Serial.println("\n>> [EMQX][P4]: Da MO Barie (0 do) tu xa.");
            }
        } else if (gateVal == "CLOSED") {
            if (emergencyNow) {
                Serial.println("\n[EMQX][P0]: TU CHOI! Dang co chay, khong duoc dong Barie!");
            } else {
                manualBarrierOpen = false;
                Serial.println("\n>> [EMQX][P4]: Da DONG Barie (90 do) tu xa.");
            }
        }
    }

    // 3. Dieu khien Quat PWM 5 muc tu Web SEPCS
    int fanLvl = 0;
    if (parseJsonIntField(body, "fanLevel", fanLvl)) {
        if (fanLvl == -1 || fanLvl == 0 || fanLvl == 25 || fanLvl == 50 || fanLvl == 75 || fanLvl == 100) {
            manualFanLevel = fanLvl;
        }
    }
    String fanModeVal = "";
    if (parseJsonStringField(body, "fanMode", fanModeVal) && fanModeVal.equalsIgnoreCase("AUTO")) {
        manualFanLevel = -1;
    }

    // 4. Dieu khien Coi bao tu Web SEPCS
    String buzzerVal = "";
    if (parseJsonStringField(body, "buzzer", buzzerVal)) {
        buzzerVal.trim();
        buzzerVal.toUpperCase();
        if (buzzerVal == "ON") {
            manualBuzzerOn = true;
        } else if (buzzerVal == "OFF" && !emergencyNow) {
            manualBuzzerOn = false;
        }
    }

    // 5. Bat/tat tru sac rieng tung o A01..A04 (khong xoa loi phan cung P1 tu xa!)
    int slotIdx = parseSlotIndexFromJson(body);
    String pillarVal = "";
    if (slotIdx >= 0 && parseJsonStringField(body, "pillarState", pillarVal)) {
        pillarVal.trim();
        pillarVal.toUpperCase();
        if (pillarVal == "STOP") {
            slotChargeAllowed[slotIdx] = false;
            slotApprovedForCharge[slotIdx] = false;
            Serial.printf("\n>> [EMQX][P4]: Tam DUNG sac o %s (GPIO %u).\n", SLOT_IDS[slotIdx], PIN_CHARGER[slotIdx]);
        } else if (pillarVal == "CHARGING") {
            slotChargeAllowed[slotIdx] = true;
            Serial.printf("\n>> [EMQX][P4]: Cho phep SAC o %s (GPIO %u).\n", SLOT_IDS[slotIdx], PIN_CHARGER[slotIdx]);
        }
    }

    applyOutputs();
    publishStatusNow();
    sepcsAfterCommand(body);
}

#if ENABLE_EMQX_MQTT
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
    String msg;
    msg.reserve(length + 1);
    for (unsigned int i = 0; i < length; i++) msg += static_cast<char>(payload[i]);
    Serial.printf("\n[EMQX RX] %s -> %s\n", topic, msg.c_str());
    applyControlJson(msg);
}

void ensureWifiAndMqtt() {
    const unsigned long now = millis();
    if (WiFi.status() != WL_CONNECTED) {
        if (now - lastWifiTryMs >= 8000UL) {
            lastWifiTryMs = now;
            Serial.printf("[WIFI] Dang ket noi lai %s...\n", WIFI_SSID);
            WiFi.begin(WIFI_SSID, WIFI_PASS);
        }
        return;
    }

    if (mqtt.connected()) return;
    if (strlen(MQTT_HOST) < 5 || strncmp(MQTT_PASS, "YOUR_", 5) == 0) return;
    if (now - lastMqttTryMs < MQTT_RETRY_MS) return;
    lastMqttTryMs = now;

    String cid      = "sepcs-wokwi-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFFFF), HEX);
    String lwtTopic = String(MQTT_PREFIX) + "/lwt";
    String ctlTopic = String(MQTT_PREFIX) + "/control";

    Serial.printf("[EMQX] Ket noi %s:%u (%s)... ", MQTT_HOST, MQTT_PORT, cid.c_str());
    if (mqtt.connect(cid.c_str(), MQTT_USER, MQTT_PASS, lwtTopic.c_str(), 1, true, "offline")) {
        Serial.println("THANH CONG!");
        mqtt.publish(lwtTopic.c_str(), "online", true);
        mqtt.subscribe(ctlTopic.c_str(), 1);
        publishStatusNow();
    } else {
        Serial.printf("THAT BAI (rc=%d)\n", mqtt.state());
    }
}
#endif

// 12. XU LY LENH TAY TU SERIAL MONITOR
void handleSerialInput() {
    if (Serial.available() > 0) {
        String input = Serial.readStringUntil('\n');
        input.trim();

        if (input.equalsIgnoreCase("O")) {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang co chay! Barie bi KHOA CUONG BUC!");
            } else {
                manualBarrierOpen = true;
                applyOutputs();
                publishStatusNow();
                Serial.println("\n>> [THU CONG][P4]: Da MO Barie (0 do).");
            }
        } else if (input.equalsIgnoreCase("C")) {
            if (isEmergency) {
                Serial.println("\n[TU CHOI NGUY HIEM][P0]: DANG CO CHAY! KHONG DUOC PHEP DONG BARIE!");
            } else {
                manualBarrierOpen = false;
                applyOutputs();
                publishStatusNow();
                Serial.println("\n>> [THU CONG][P4]: Da DONG Barie (90 do).");
            }
        } else if (input.length() > 0 && isDigit(input.charAt(0))) {
            int testAngle = input.toInt();
            if (testAngle >= 0 && testAngle <= 180 && !isEmergency) {
                barrierServo.write(testAngle);
                Serial.printf("\n>> [TEST SERVO][P4]: Da xoay can den: %d do!\n", testAngle);
            }
        }
    }
}

float pushAndMedian3(int i, float rawCm) {
    ultraHist[i][ultraHistIdx[i]] = rawCm;
    ultraHistIdx[i] = (ultraHistIdx[i] + 1) % 3;
    if (ultraHistCount[i] < 3) ultraHistCount[i]++;
    if (ultraHistCount[i] == 1) return rawCm;
    if (ultraHistCount[i] == 2) return (ultraHist[i][0] + ultraHist[i][1]) * 0.5f;
    float a = ultraHist[i][0], b = ultraHist[i][1], c = ultraHist[i][2];
    if ((a >= b && a <= c) || (a <= b && a >= c)) return a;
    if ((b >= a && b <= c) || (b <= a && b >= c)) return b;
    return c;
}

// 13. CHU KY QUET HE THONG (MOI 1 GIAY)
void runSystemCycle() {
    const unsigned long cycleNow = millis();

    // 1. DOC SIEU AM HC-SR04 (4 O) + MEDIAN-3 + XAC NHAN <= 5cm DU 30 GIAY
    anyCarParked = false;
    parkedCount = 0;

    for (int i = 0; i < 4; i++) {
        digitalWrite(PIN_TRIG_COMMON, LOW);
        delayMicroseconds(2);
        digitalWrite(PIN_TRIG_COMMON, HIGH);
        delayMicroseconds(10);
        digitalWrite(PIN_TRIG_COMMON, LOW);

        long duration = pulseIn(PIN_ECHO[i], HIGH, 12000);
        float rawCm = 200.0f;
        if (duration > 0) {
            float d = (float)duration * 0.0343f / 2.0f;
            if (d >= 0.5f && d <= 200.0f) rawCm = d;
        }
        distances[i] = pushAndMedian3(i, rawCm);

        if (!isOccupied[i]) {
            if (distances[i] <= DIST_PARKED_LIMIT) {
                parkDropStartMs[i] = 0;
                if (parkHoldStartMs[i] == 0) parkHoldStartMs[i] = cycleNow;
                unsigned long heldMs = cycleNow - parkHoldStartMs[i];
                parkConfirmSec[i] = (uint16_t)min(PARK_CONFIRM_MS / 1000UL, heldMs / 1000UL);
                if (heldMs >= PARK_CONFIRM_MS) {
                    isOccupied[i] = true;
                    emptyHoldStartMs[i] = 0;
                    parkConfirmSec[i] = (uint16_t)(PARK_CONFIRM_MS / 1000UL);
                    Serial.printf("\n>> [HC-SR04]: O %s da dung <= 5cm du 30s -> XAC NHAN CO XE!\n", SLOT_IDS[i]);
                }
            } else if (parkHoldStartMs[i] > 0 && distances[i] < DIST_EMPTY_LIMIT) {
                if (parkDropStartMs[i] == 0) parkDropStartMs[i] = cycleNow;
                if ((cycleNow - parkDropStartMs[i]) >= 1200UL) {
                    parkHoldStartMs[i] = 0;
                    parkDropStartMs[i] = 0;
                    parkConfirmSec[i] = 0;
                }
            } else {
                parkHoldStartMs[i] = 0;
                parkDropStartMs[i] = 0;
                parkConfirmSec[i] = 0;
            }
        } else {
            parkConfirmSec[i] = (uint16_t)(PARK_CONFIRM_MS / 1000UL);
            if (distances[i] >= DIST_EMPTY_LIMIT) {
                if (emptyHoldStartMs[i] == 0) emptyHoldStartMs[i] = cycleNow;
                if ((cycleNow - emptyHoldStartMs[i]) >= EMPTY_CONFIRM_MS) {
                    isOccupied[i] = false;
                    parkHoldStartMs[i] = 0;
                    emptyHoldStartMs[i] = 0;
                    parkConfirmSec[i] = 0;
                    slotChargeAllowed[i] = true;
                    slotApprovedForCharge[i] = false;
                    slotTempFault[i] = false;
                    tempBadStreak[i] = 0;
                }
            } else {
                emptyHoldStartMs[i] = 0;
            }
        }

        if (isOccupied[i]) {
            anyCarParked = true;
            parkedCount++;
        }
        #if ENABLE_EMQX_MQTT
            if (mqtt.connected()) mqtt.loop();
        #endif
        delay(25);
    }

    // 2. DOC NHIET DO & RoR (DS18B20 NON-BLOCKING)
    unsigned long now = millis();

    if (camLinkOnline && (now - lastCamSyncMs > 12000UL)) {
        camLinkOnline = false;
        camOccluded = false;
        camPcccAlarm = false;
        hasCamOccupiedField = false;
        for (int i = 0; i < 4; i++) {
            camOccupied[i] = false;
            camCableConnected[i] = false;
            camAligned[i] = true;
            camAlignCode[i] = 0;
            camCableCode[i] = 0;
        }
    }

    evaluateSlotApprovals();

    bool needTempPoll[4] = {false, false, false, false};
    bool anyNeedPoll = false;
    for (int i = 0; i < 4; i++) {
        needTempPoll[i] = slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched || slotTempFault[i];
        if (needTempPoll[i]) {
            anyNeedPoll = true;
        } else {
            tempProbeActive[i] = false;
            tempRates[i] = 0.0f;
            wasProbeActive[i] = false;
            tempBadStreak[i] = 0;
            tempGoodStreak[i] = 0;
            rorSpikeStreak[i] = 0;
        }
    }

    if (!anyNeedPoll) {
        tempConversionPending = false;
        anyTempProbeActive = false;
        maxTempC = -50.0f;
    } else if (!tempConversionPending) {
        tempSensors.requestTemperatures();
        tempConversionStartMs = millis();
        tempConversionPending = true;
        anyTempProbeActive = false;
        maxTempC = -50.0f;
    } else if ((millis() - tempConversionStartMs) >= DS18B20_CONV_MS) {
        const int busDevCount = tempSensors.getDeviceCount();
        anyTempProbeActive = false;
        maxTempC = -50.0f;
        for (int i = 0; i < 4; i++) {
            if (!needTempPoll[i]) continue;

            float t = DEVICE_DISCONNECTED_C;
            if (sensorMapped[i]) {
                t = tempSensors.getTempC(slotAddresses[i]);
            } else if (slotToIndex[i] >= 0 && slotToIndex[i] < busDevCount) {
                bool indexClaimed = false;
                for (int j = 0; j < 4; j++) {
                    if (j != i && sensorMapped[j] && slotToIndex[j] == slotToIndex[i]) {
                        indexClaimed = true;
                        break;
                    }
                }
                if (!indexClaimed) {
                    t = tempSensors.getTempCByIndex(slotToIndex[i]);
                }
            }

            if (t >= 125.0f && t <= 128.0f) {
                t = 125.0f;
            }
            const bool is85PowerOnGlitch = (t == 85.0f && (!wasProbeActive[i] || prevTemps[i] < 60.0f));
            if (t > -50.0f && t <= 125.0f && !is85PowerOnGlitch) {
                tempBadStreak[i] = 0;
                if (slotTempFault[i]) {
                    if (tempGoodStreak[i] < 255) tempGoodStreak[i]++;
                    if (tempGoodStreak[i] >= 2) {
                        slotTempFault[i] = false;
                        tempGoodStreak[i] = 0;
                    }
                }
                const bool activeNow = !slotTempFault[i] && (slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched);
                tempProbeActive[i] = activeNow;
                if (activeNow) {
                    float dt = (lastSlotTempMs[i] > 0) ? ((float)(now - lastSlotTempMs[i]) / 1000.0f) : 1.0f;
                    if (dt < 0.5f) dt = 0.5f;
                    lastSlotTempMs[i] = now;
                    if (!wasProbeActive[i]) {
                        temperatures[i] = t;
                        prevTemps[i] = t;
                        tempRates[i] = 0.0f;
                        rorSpikeStreak[i] = 0;
                        wasProbeActive[i] = true;
                    } else {
                        prevTemps[i] = temperatures[i];
                        temperatures[i] = t;
                        tempRates[i] = (temperatures[i] - prevTemps[i]) / dt;
                        if (tempRates[i] >= ROR_LIMIT && temperatures[i] >= 35.0f) {
                            if (rorSpikeStreak[i] < 255) rorSpikeStreak[i]++;
                        } else {
                            rorSpikeStreak[i] = 0;
                        }
                    }
                    anyTempProbeActive = true;
                    if (temperatures[i] > maxTempC) maxTempC = temperatures[i];
                }
            } else {
                tempGoodStreak[i] = 0;
                if (tempBadStreak[i] < 255) tempBadStreak[i]++;
                if (tempBadStreak[i] >= 3) {
                    slotTempFault[i] = true;
                    slotApprovedForCharge[i] = false;
                    tempProbeActive[i] = false;
                    wasProbeActive[i] = false;
                    tempRates[i] = 0.0f;
                    rorSpikeStreak[i] = 0;
                } else if ((slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched) && wasProbeActive[i]) {
                    tempProbeActive[i] = true;
                    anyTempProbeActive = true;
                    if (temperatures[i] > maxTempC) maxTempC = temperatures[i];
                } else {
                    tempProbeActive[i] = false;
                }
            }
        }

        bool stillNeedPoll = false;
        for (int i = 0; i < 4; i++) {
            if (slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched || slotTempFault[i]) {
                stillNeedPoll = true;
                break;
            }
        }
        if (stillNeedPoll) {
            tempSensors.requestTemperatures();
            tempConversionStartMs = millis();
            tempConversionPending = true;
        } else {
            tempConversionPending = false;
        }
    } else {
        anyTempProbeActive = false;
        maxTempC = -50.0f;
        for (int i = 0; i < 4; i++) {
            if ((slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched) && wasProbeActive[i] && !slotTempFault[i]) {
                tempProbeActive[i] = true;
                anyTempProbeActive = true;
                if (temperatures[i] > maxTempC) maxTempC = temperatures[i];
            } else {
                tempProbeActive[i] = false;
            }
        }
    }

    // 3. DOC GAS (WOKWI ADC 0..4095)
    gasValue = analogRead(PIN_GAS_AOUT);
    gasPct   = constrain((gasValue * 100) / GAS_ADC_MAX, 0, 100);

    // 4. DANH GIA AN TOAN PCCC
    bool dangerOverheat = false;
    warmOverheat = false;

    for (int i = 0; i < 4; i++) {
        if (!tempProbeActive[i]) continue;
        if (temperatures[i] >= TEMP_DANGER_LIMIT || rorSpikeStreak[i] >= 2) {
            dangerOverheat = true;
        }
        if (temperatures[i] >= TEMP_WARN_LIMIT) {
            warmOverheat = true;
        }
    }
    sensorEmergency = (gasValue >= GAS_FIRE_LIMIT || dangerOverheat);
    if (sensorEmergency) {
        p0SafetyLatched = true;
        safeBelowSinceMs = 0;
    }
    updateResetSafetyTimer();

    // 5. THUC THI BO PHAN XU UU TIEN P0 -> P5
    applyOutputs();

    if (currentFsmState != prevFsmState) {
        const String prevCopy = prevFsmState;
        prevFsmState = currentFsmState;
        publishStatusNow();
        #if ENABLE_SUPABASE_PUSH
        String reason = "[" + activePriorityLevel + "] " + activePriorityReason;
        pushSafetyEventToSupabase(prevCopy, currentFsmState, reason);
        #endif
    }

    // 6. IN BANG GIAM SAT TAI SERIAL MONITOR
    Serial.println("\n----------------- [WOKWI DEMO] BANG GIAM SAT -----------------");
    for (int i = 0; i < 4; i++) {
        String occLabel = isOccupied[i]
            ? String("[CO XE]")
            : (parkHoldStartMs[i] > 0
                ? (String("[CHO ") + String(parkConfirmSec[i]) + "/30s]")
                : String("[TRONG]"));
        String tempInfo = slotTempFault[i]
            ? String("[LOI CAM BIEN]")
            : (tempProbeActive[i]
                ? (String(temperatures[i], 1) + "°C (RoR: " + String(tempRates[i], 2) + ")")
                : String("--°C [NGU]"));
        Serial.printf("O %d (%s): %-11s (%.1fcm) | T: %-18s | PWM Sac: %3d%% %s\n",
            i + 1,
            SLOT_IDS[i],
            occLabel.c_str(),
            distances[i],
            tempInfo.c_str(),
            chargingPower[i],
            (slotTempFault[i])          ? "-> [P1: KHOA O - LOI CAM BIEN NHIET!]" :
            (isSlotAlignBlocked(i))     ? "-> [P2: TU CHOI SAC - DO LECH/CHEO!]" :
            (isSlotOccludedBlocked(i))  ? "-> [P2: CHAN SAC MOI - CAMERA BI CHE!]" :
            (isSlotWaitingCamera(i))    ? "-> [P2: CHO DONG THUAN CAMERA AI]" :
            (chargingPower[i] == 100)   ? "-> [SAC 100% - Gat SW len de bat]" :
            (chargingPower[i] == 50)    ? "-> [P3: GIAM TOC 50%]" : "-> [KHOA SAC]");
    }

    Serial.printf(">> UU TIEN: [%s] %s\n",
        activePriorityLevel.c_str(),
        activePriorityReason.c_str());

    Serial.printf(">> TONG XE DANG DO: %d/4 xe | RELAY D2: %s\n",
        parkedCount,
        isEmergency ? "!!! CAT KHAN CAP PCCC !!!" :
        (relayCurrentlyClosed ? "DONG CAP NGUON [RELAY D2]" : "NGAT (Standby Zero-Power)"));

    Serial.printf(">> KHI GAS: %d/%d (%d%%) %s | QUAT: %d%%\n",
        gasValue, GAS_ADC_MAX, gasPct,
        (gasValue >= GAS_FIRE_LIMIT) ? "[BAO DONG CHAY!]" : "[Sach]",
        effectiveFanPct);

    Serial.printf(">> BARIE: %s | EMQX: %s | CAM: %s\n",
        isEmergency ? "[MO DUNG THANG (0°) - KHOA AN TOAN CHAY]" :
        (manualBarrierOpen ? "[DANG MO (0°)]" : "[DANG DONG (90°)]"),
        mqtt.connected() ? "ONLINE" : "OFFLINE",
        camLinkOnline ? (camOccluded ? "FUSION (BI CHE - FAIL-SAFE)" : "FUSION") : "DOC LAP 24/7");
    Serial.println("--------------------------------------------------------------");
}

// 14. SETUP & LOOP
void setup() {
    Serial.begin(115200);
    delay(400);
    Serial.println("\n=======================================================");
    Serial.println("  SEPCS [WOKWI DEMO] — EMQX CLOUD + SUPABASE (P0->P5)");
    Serial.println("=======================================================");

    pinMode(PIN_TRIG_COMMON, OUTPUT);
    digitalWrite(PIN_TRIG_COMMON, LOW);
    for (int i = 0; i < 4; i++) {
        pinMode(PIN_ECHO[i], INPUT);
    }

    ESP32PWM::allocateTimer(0);
    barrierServo.setPeriodHertz(50);
    barrierServo.attach(PIN_SERVO_BARRIER, 500, 2400);
    barrierServo.write(BARRIER_CLOSED_ANGLE);

    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcAttach(PIN_FAN_PWM, 5000, 8);
    #else
        ledcSetup(8, 5000, 8);
        ledcAttachPin(PIN_FAN_PWM, 8);
    #endif
    writeFanPwm(DEFAULT_FAN_PCT);

    for (int i = 0; i < 4; i++) {
        setChargerPower(i, 0);
    }

    pinMode(PIN_MASTER_RELAY, OUTPUT);
    digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);

    digitalWrite(PIN_BUZZER, BUZZER_IDLE_LEVEL);
    pinMode(PIN_BUZZER, OUTPUT);
    setBuzzerOutput(false);

    analogReadResolution(12);
    pinMode(PIN_GAS_AOUT, INPUT);

    Serial.println("[HW] Profile: WOKWI_DEMO (TRIG=D12, RELAY=D2, BUZZER=D33 Active-HIGH, 4xPWM=D5/D18/D19/D21)");

    // Map 4 DS18B20 theo ROM mo phong Wokwi (00..01 -> 00..04 trong diagram.json), kem du phong 1-1
    tempSensors.begin();
    int devCount = tempSensors.getDeviceCount();
    DeviceAddress discoveredAddrs[8];
    int discoveredIdx[8];
    bool discoveredUsed[8] = {false, false, false, false, false, false, false, false};
    int validFound = 0;
    for (int idx = 0; idx < devCount && validFound < 8; idx++) {
        DeviceAddress addr;
        if (tempSensors.getAddress(addr, idx)) {
            memcpy(discoveredAddrs[validFound], addr, 8);
            discoveredIdx[validFound] = idx;
            Serial.printf("[DS18B20] #%d ROM=%02X:%02X:%02X:%02X:%02X:%02X:%02X:%02X\n",
                idx, addr[0], addr[1], addr[2], addr[3], addr[4], addr[5], addr[6], addr[7]);
            validFound++;
        }
    }
    for (int k = 0; k < validFound; k++) {
        const DeviceAddress& addr = discoveredAddrs[k];
        int zeroCnt = 0;
        int wokwiSlot = -1;
        for (int b = 1; b < 7; b++) {
            if (addr[b] == 0x00) zeroCnt++;
            else if (addr[b] >= 0x01 && addr[b] <= 0x04 && wokwiSlot < 0) wokwiSlot = addr[b] - 1;
        }
        if (zeroCnt >= 4 && wokwiSlot >= 0 && wokwiSlot < 4 && !sensorMapped[wokwiSlot]) {
            memcpy(slotAddresses[wokwiSlot], addr, 8);
            slotToIndex[wokwiSlot] = discoveredIdx[k];
            sensorMapped[wokwiSlot] = true;
            discoveredUsed[k] = true;
        }
    }
    for (int k = 0; k < validFound; k++) {
        if (discoveredUsed[k]) continue;
        for (int s = 0; s < 4; s++) {
            if (!sensorMapped[s]) {
                memcpy(slotAddresses[s], discoveredAddrs[k], 8);
                slotToIndex[s] = discoveredIdx[k];
                sensorMapped[s] = true;
                discoveredUsed[k] = true;
                break;
            }
        }
    }

    tempSensors.setWaitForConversion(true);
    tempSensors.requestTemperatures();
    for (int i = 0; i < 4; i++) {
        float t = DEVICE_DISCONNECTED_C;
        if (sensorMapped[i]) t = tempSensors.getTempC(slotAddresses[i]);
        if (t > -50.0f && t < 125.0f && t != 85.0f) {
            temperatures[i] = t;
            prevTemps[i] = t;
        }
    }
    tempSensors.setWaitForConversion(false);

    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    Serial.printf("[WIFI] Dang ket noi %s", WIFI_SSID);
    unsigned long t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 10000UL) {
        delay(250);
        Serial.print(".");
    }
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n[WIFI] Da ket noi! IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\n[WIFI] Chua co mang — PCCC cuc bo van chay & se tu dong ket noi lai.");
    }

    #if ENABLE_EMQX_MQTT
        mqttNet.setInsecure();
        mqtt.setServer(MQTT_HOST, MQTT_PORT);
        mqtt.setBufferSize(2560);
        mqtt.setKeepAlive(30);
        mqtt.setSocketTimeout(5);
        mqtt.setCallback(onMqttMessage);
    #endif

    lastTempReadMs = millis();
    Serial.println(">> WOKWI DEMO SAN SANG HOAT DONG (EMQX + SUPABASE 24/7)!");
}

void loop() {
    const unsigned long now = millis();

    handleSerialInput();

    #if ENABLE_EMQX_MQTT
        ensureWifiAndMqtt();
        if (mqtt.connected()) {
            mqtt.loop();
        }
    #endif

    if (now - lastCycleMs >= CYCLE_INTERVAL_MS) {
        lastCycleMs = now;
        runSystemCycle();
    }

    #if ENABLE_EMQX_MQTT
        if (mqtt.connected() && now - lastMqttPubMs >= MQTT_PUB_INTERVAL_MS) {
            lastMqttPubMs = now;
            publishStatusNow();
        }
    #endif

    #if ENABLE_SUPABASE_PUSH
        if (!camLinkOnline && now - lastSupabaseMs >= SUPABASE_INTERVAL_MS) {
            lastSupabaseMs = now;
            pushTelemetryToSupabase();
        }
    #endif
}
