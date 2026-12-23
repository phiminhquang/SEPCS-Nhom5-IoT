// 14. SETUP & LOOP
void setup() {
    // 1. KHOA TRANG THAI AN TOAN TAT CA CHAN NGAY KHI BOOT (tranh float / glitch trong 400ms dau)
    //    Luon ghi digitalWrite() TRUOC pinMode(..., OUTPUT) de tranh xung nhon khi chuyen chieu.
    pinMode(PIN_FAN_PWM, INPUT_PULLDOWN);
    digitalWrite(PIN_FAN_PWM, LOW);          // D4:  MOSFET quat (Active-HIGH) -> LOW = TAT (0%)
    pinMode(PIN_FAN_PWM, OUTPUT);

    digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED); // D22: Relay tong (Active-HIGH) -> LOW = NGAT
    pinMode(PIN_MASTER_RELAY, OUTPUT);

    digitalWrite(PIN_BUZZER, BUZZER_IDLE_LEVEL);   // D33: Coi 3 chan (Active-LOW) -> HIGH = TAT
    pinMode(PIN_BUZZER, OUTPUT);

    digitalWrite(PIN_SERVO_BARRIER, LOW);          // D13: Servo barie -> LOW = giu yen truoc khi attach LEDC
    pinMode(PIN_SERVO_BARRIER, OUTPUT);

    for (int i = 0; i < 4; i++) {
        // D16, D19, D25, D17: 4 kenh PWM LED sac (Active-LOW) -> HIGH (3.3V) = TAT (chenh ap 0V voi COM 3.3V)
        digitalWrite(PIN_CHARGER[i], CHARGER_PWM_ACTIVE_LOW ? HIGH : LOW);
        pinMode(PIN_CHARGER[i], OUTPUT);

        // D23, D26, D18, D27: 4 chan TRIG HC-SR04 -> LOW = nghi, khong ban xung gia
        digitalWrite(PIN_TRIG[i], LOW);
        pinMode(PIN_TRIG[i], OUTPUT);

        // D35, D26, D27, D14: ECHO HC-SR04 (da co chia ap phan cung 10k/(10k+5.1k) keo xuong GND; khong bat PULLDOWN noi de giu du 3.0V)
        pinMode(PIN_ECHO[i], (i < ACTIVE_ULTRASONIC_COUNT || PIN_ECHO[i] >= 34) ? INPUT : INPUT_PULLDOWN);
    }

    // Bus open-drain (OneWire D15 & I2C OLED D21/D32) -> INPUT_PULLUP
    pinMode(PIN_ONEWIRE_DATA, INPUT_PULLUP);
    #if ENABLE_OLED_SH1106
        pinMode(PIN_OLED_SDA, INPUT_PULLUP);
        pinMode(PIN_OLED_SCL, INPUT_PULLUP);
    #endif

    // Chan trong D12 (strapping MTDI) -> keo xuong GND noi, khong de float
    pinMode(12, INPUT_PULLDOWN);
    // GPIO0 (BOOT, strapping): board co san tro keo len -> bat them PULLUP noi cho chac, khong de float
    pinMode(0, INPUT_PULLUP);
    // Chan strapping de trong (19/12 ne hoan toan D2/D5/D12, board 30 chan khong ra GPIO0):
    // D2 phai LOW/tha noi luc boot -> PULLDOWN; D5 mac dinh keo len -> PULLUP (giu dung muc mac dinh cua chip)
    pinMode(2, INPUT_PULLDOWN);
    pinMode(5, INPUT_PULLUP);

    Serial.begin(115200);
    delay(400);
    Serial.println("\n=======================================================");
    Serial.println("  SEPCS [ESP32 REAL BOARD] — EMQX + SUPABASE (P0->P5)");
    Serial.println("=======================================================");

    setBuzzerOutput(false);
    attachUltrasonicEchoInterrupts();
    loadUltraCalibration();
    loadTempCalibration();

    // Khoi tao Servo D13 (Kenh 0, 50Hz 16-bit) va Quat D4 (Kenh 4, 5kHz 8-bit) tren 2 timer LEDC doc lap
    commandBarrierServoUs(SERVO_CLOSED_US, true);

    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcAttachChannel(PIN_FAN_PWM, FAN_PWM_FREQ_HZ, 8, FAN_LEDC_CHANNEL);
    #else
        ledcSetup(FAN_LEDC_CHANNEL, FAN_PWM_FREQ_HZ, 8);
        ledcAttachPin(PIN_FAN_PWM, FAN_LEDC_CHANNEL);
    #endif
    writeRawFanDuty(0);

    for (int i = 0; i < 4; i++) {
        #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
            chargerPwmReady[i] = ledcAttachChannel(PIN_CHARGER[i], CHARGER_PWM_FREQ_HZ, 8, CHARGER_LEDC_CHANNELS[i]);
        #else
            ledcSetup(CHARGER_LEDC_CHANNELS[i], CHARGER_PWM_FREQ_HZ, 8);
            ledcAttachPin(PIN_CHARGER[i], CHARGER_LEDC_CHANNELS[i]);
            chargerPwmReady[i] = true;
        #endif
        if (!chargerPwmReady[i]) {
            Serial.printf("[CHARGER] LOI khoi tao LEDC PWM %s (D%u, ch=%u)!\n",
                          SLOT_IDS[i], PIN_CHARGER[i], CHARGER_LEDC_CHANNELS[i]);
        }
        setChargerPower(i, 0);
    }

    analogReadResolution(12);
    pinMode(PIN_GAS_AOUT, INPUT);

    #if ENABLE_OLED_SH1106
        if (initOledDisplay()) {
            showOledBootSplash("Dang khoi tao cam bien", "4xHC-SR04 + 4xDS18B20");
        }
    #endif

    Serial.printf("[HW] Profile: ESP32_REAL_BOARD (TRIG={D%d,D%d,D%d,D%d} SEQ+ISR, HC-SR04=%d/4, RELAY=D%d, BUZZER=D%d Active-LOW, MOS=D%d)\n",
        PIN_TRIG[0], PIN_TRIG[1], PIN_TRIG[2], PIN_TRIG[3],
        ACTIVE_ULTRASONIC_COUNT, PIN_MASTER_RELAY, PIN_BUZZER, PIN_FAN_PWM);

    // Quet & anh xa 4 cam bien DS18B20 thuc te (ho tro SLOT_ROM_OVERRIDE + tu dong gan 1-1 khong trung lap)
    tempSensors.begin();
    int devCount = tempSensors.getDeviceCount();
    Serial.printf("[DS18B20] Phat hien %d cam bien tren bus D%d.\n", devCount, PIN_ONEWIRE_DATA);
    DeviceAddress discoveredAddrs[8];
    int discoveredIdx[8];
    bool discoveredUsed[8] = {false, false, false, false, false, false, false, false};
    int validFound = 0;
    for (int idx = 0; idx < devCount && validFound < 8; idx++) {
        DeviceAddress addr;
        if (tempSensors.getAddress(addr, idx)) {
            memcpy(discoveredAddrs[validFound], addr, 8);
            discoveredIdx[validFound] = idx;
            Serial.printf("  #%d ROM={0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X}\n",
                idx, addr[0], addr[1], addr[2], addr[3], addr[4], addr[5], addr[6], addr[7]);
            validFound++;
        }
    }

    // Buoc 1: Khop cac ROM da khai bao trong SLOT_ROM_OVERRIDE
    for (int s = 0; s < 4; s++) {
        if (isZeroRom(SLOT_ROM_OVERRIDE[s])) continue;
        for (int k = 0; k < validFound; k++) {
            if (!discoveredUsed[k] && romEquals(discoveredAddrs[k], SLOT_ROM_OVERRIDE[s])) {
                memcpy(slotAddresses[s], discoveredAddrs[k], 8);
                slotToIndex[s] = discoveredIdx[k];
                sensorMapped[s] = true;
                discoveredUsed[k] = true;
                break;
            }
        }
    }
    // Buoc 2: Tu dong gan 1-1 cac cam bien con lai vao cac o chua map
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
    printMappedDs18b20Roms();

    tempSensors.setWaitForConversion(true);
    tempSensors.requestTemperatures();
    for (int i = 0; i < 4; i++) {
        float t = DEVICE_DISCONNECTED_C;
        if (sensorMapped[i]) t = tempSensors.getTempC(slotAddresses[i]);
        if (t > -50.0f && t < 125.0f && t != 85.0f) {
            slotRawTempC[i] = t;
            t += tempOffsetC[i];
            temperatures[i] = t;
            prevTemps[i] = t;
            slotLiveTempC[i] = t;
            slotLiveTempOk[i] = true;
        }
    }
    tempSensors.setWaitForConversion(false);

    // Ket noi Wi-Fi (timeout 10s; PCCC cuc bo luon chay doc lap du mat Wi-Fi)
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false); // Giu radio Wi-Fi thuc lien tuc de bat tay UDP LAN voi Camera_Vision < 10ms
    if (strcmp(WIFI_SSID, "TEN_WIFI_CUA_BAN") == 0) {
        Serial.println("[WIFI] LUU Y: Chua doi WIFI_SSID/WIFI_PASS trong Secrets.h (scripts/wifi_config_tool.py) -> dang chay PCCC cuc bo!");
        #if ENABLE_OLED_SH1106
            showOledBootSplash("Chua nhap Wi-Fi!", "Chay PCCC cuc bo");
        #endif
    } else {
        #if ENABLE_OLED_SH1106
            showOledBootSplash("Quet Wi-Fi 2.4GHz...", WIFI_SSID);
        #endif
        // Quet nhanh 2.4GHz de chon ngay mang dang phat (#1 Nha -> #2  -> #3 )
        int nPre = WiFi.scanNetworks(false, false, false, 150);
        // 21/12: ghi lai SONG MANH NHAT cua tung mang da biet -> thu mang manh nhat truoc (dang o T4 thi vao T4, khong vao T3)
        int32_t bestRssi[WIFI_PROFILE_COUNT];
        for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) bestRssi[k] = -1000;
        for (int i = 0; i < nPre; i++) {
            String s = WiFi.SSID(i);
            for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
                const char* ps = nullptr;
                const char* pp = nullptr;
                if (getWifiProfile(k, ps, pp) && s == ps && WiFi.RSSI(i) > bestRssi[k]) bestRssi[k] = WiFi.RSSI(i);
            }
        }
        WiFi.scanDelete();

        // Thu tu thu ket noi: mang quet thay (song manh -> yeu), sau do cac mang du phong con lai
        uint8_t tryOrder[WIFI_PROFILE_COUNT];
        uint8_t tryCount = 0;
        bool used[WIFI_PROFILE_COUNT] = {};
        for (uint8_t r = 0; r < WIFI_PROFILE_COUNT; r++) {
            int best = -1;
            for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
                const char* ps = nullptr; const char* pp = nullptr;
                if (used[k] || bestRssi[k] <= -1000 || !getWifiProfile(k, ps, pp)) continue;
                if (best < 0 || wifiRank(k, bestRssi[k]) > wifiRank((uint8_t)best, bestRssi[best])) best = k;
            }
            if (best < 0) break;
            used[best] = true;
            tryOrder[tryCount++] = (uint8_t)best;
            const char* seenSsid = nullptr; const char* seenPass = nullptr;
            getWifiProfile((uint8_t)best, seenSsid, seenPass);
            Serial.printf("[WIFI] Thay '%s' (RSSI %ld dBm)%s\n", seenSsid, (long)bestRssi[best], best == WIFI_HOTSPOT_SLOT ? " [HOTSPOT uu tien]" : "");
        }
        for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
            const char* ps = nullptr; const char* pp = nullptr;
            if (!used[k] && getWifiProfile(k, ps, pp)) tryOrder[tryCount++] = k;
        }

        for (uint8_t idx = 0; idx < tryCount && WiFi.status() != WL_CONNECTED; idx++) {
            activeWifiSlot = tryOrder[idx];
            const char* curSsid = nullptr;
            const char* curPass = nullptr;
            if (!getWifiProfile(activeWifiSlot, curSsid, curPass)) continue;
            #if ENABLE_OLED_SH1106
                showOledBootSplash(idx == 0 ? "Dang ket noi Wi-Fi..." : "Thu Wi-Fi du phong...", curSsid);
            #endif
            if (idx > 0) {
                WiFi.disconnect(false, false);
                delay(80);
            }
            if (strlen(curPass) > 0) WiFi.begin(curSsid, curPass);
            else                     WiFi.begin(curSsid);
            Serial.printf("%s[WIFI] Dang ket noi %s", idx == 0 ? "" : "\n", curSsid);
            unsigned long t0 = millis();
            while (WiFi.status() != WL_CONNECTED && millis() - t0 < 8000UL) {
                serviceBarrierServo();
                delay(20);
                if (((millis() - t0) % 260UL) < 20UL) Serial.print(".");
            }
        }
        if (WiFi.status() == WL_CONNECTED) {
            WiFi.setSleep(false);
            String ipStr = WiFi.localIP().toString();
            Serial.printf("\n[WIFI] Da ket noi '%s'! IP: %s\n", WiFi.SSID().c_str(), ipStr.c_str());
            #if ENABLE_OLED_SH1106
                String ipLine = "IP: " + ipStr;
                showOledBootSplash(ipLine.c_str(), WiFi.SSID().c_str());
                delay(1200);
            #endif
        } else {
            Serial.println("\n[WIFI] Chua vao duoc Wi-Fi — PCCC cuc bo van chay & se tu thu lai.");
            #if ENABLE_OLED_SH1106
                showOledBootSplash("Chua co Wi-Fi 2.4G", "PCCC cuc bo SAN SANG");
                delay(1000);
            #endif
        }
    }

    #if ENABLE_ESPNOW_DISPLAY
        initEspNowDisplayBridge();
    #endif

    #if ENABLE_EMQX_MQTT
        mqttNet.setInsecure();
        mqtt.setServer(MQTT_HOST, MQTT_PORT);
        mqtt.setBufferSize(MQTT_BUFFER_BYTES);
        mqtt.setKeepAlive(30);
        mqtt.setSocketTimeout(5);
        mqtt.setCallback(onMqttMessage);
    #endif

    lastTempReadMs = millis();
    writeFanPwm(DEFAULT_FAN_PCT);
    Serial.println(">> ESP32 REAL BOARD SAN SANG HOAT DONG!");
    Serial.println("   Lenh Serial: O=Mo(680us), C=Dong(1200us), 1=950us, 2=1200us, 3=680us, 680..2400=Xung us (min 680: duoi muc nay sut ap tat OLED), ROM=DS18B20, a/b/d/e=Test OLED");
    Serial.println("   Relay tong D22: RELAY_ON | RELAY_OFF (ngat, giu PWM) | RELAY_AUTO | R=test dong 5s | PDIAG=xung moi 4 kenh | P1..P4 <0-100> | PAUTO");
    Serial.println("   Hieu chinh HC-SR04: CAL A01 8 -> CAL A01 18 (2 diem) | CAL ALL 8 -> CAL ALL 18 (ca 4 o) | CAL SHOW | CAL RESET A01 | CAL RESET ALL");
}

void serviceChargingRamp() {
    static unsigned long lastTickMs = 0;
    const unsigned long now = millis();
    if (now - lastTickMs < 100UL) return;
    lastTickMs = now;
    if (isEmergency || systemStopped || faultedSlotCount >= 4) return;
    for (int i = 0; i < 4; i++) {
        if (chargerBreathMode[i] || manualChargerPwm[i] >= 0) continue;
        if (isSlotGunPlugged(i) && !slotChargeFull[i]) {
            advanceSlotCharging(i, now);
        }
    }
}

// XUNG MOI KIEM TRA HO MACH (KHI KHONG CO CAMERA)
// Sung sac = cong tac gat noi tiep LED moi o: +3.3V -> Relay -> 330R -> LED -> CONG TAC -> chan PWM
// Gat BAT = cam sung (mach kin), gat TAT = rut sung (HO MACH). Xem firmware/SO_DO_CHAN_CAM.md muc 2.3.
// Khi Camera mat ket noi / bi che, ESP32 khong nhin thay sung sac -> dung "xung moi":
// tha noi chan PWM ~6ms (relay dang dong cap 3.3V) va doc lai -> HIGH = sung dang cam (mach kin), LOW = HO MACH (da rut).
// Mat tin hieu HOAC bi che Camera: xe moi duoc sieu am xac nhan (15s) + xung moi thay sung da cam 2 lan -> cho sac tran 50% PWM.
// O dang sac bi HO MACH 2 lan lien tiep -> ngat PWM o do.
constexpr uint32_t LOAD_PROBE_PERIOD_MS = 3000UL;

static void reattachChargerPwm(int i) {
    const uint8_t p = PIN_CHARGER[i];
    digitalWrite(p, CHARGER_PWM_ACTIVE_LOW ? HIGH : LOW);
    pinMode(p, OUTPUT);
    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        chargerPwmReady[i] = ledcAttachChannel(p, CHARGER_PWM_FREQ_HZ, 8, CHARGER_LEDC_CHANNELS[i]);
    #else
        ledcAttachPin(p, CHARGER_LEDC_CHANNELS[i]);
        chargerPwmReady[i] = true;
    #endif
    setChargerPower(i, (uint8_t)chargingPower[i]);
}

// Doc xung moi tren chan da tach PWM: 1 = mach kin, 0 = ho mach, -1 = chua chac
// Cach 1 (co tro 10k song song LED): PULLDOWN noi ~45k chia voi 10k -> chan ~2.7V khi cong tac BAT -> HIGH chac chan.
// Cach 2 (chua gan tro): tha noi 50us x8 (PSCAN 19/12: kin 18/20, ho 0/20).
static int8_t probePinRaw(uint8_t p) {
    int pd = 0;
    for (int k = 0; k < 3; k++) { pinMode(p, INPUT_PULLDOWN); delay(1); pd += digitalRead(p); }
    if (pd >= 3) return 1;
    int hi = 0;
    for (int k = 0; k < PROBE_SAMPLES; k++) {
        pinMode(p, OUTPUT); digitalWrite(p, LOW); delay(2);
        pinMode(p, INPUT); delayMicroseconds(PROBE_FLOAT_US);
        hi += digitalRead(p);
    }
    if (hi >= PROBE_CLOSED_MIN) return 1;
    if (hi <= PROBE_OPEN_MAX) return 0;
    return -1;
}

static int8_t probeChargerLoad(int i) {
    const uint8_t p = PIN_CHARGER[i];
    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcDetach(p);
    #else
        ledcDetachPin(p);
    #endif
    const int8_t r = probePinRaw(p);
    reattachChargerPwm(i);
    return r;
}

void serviceNoCamLoadProbe() {
    static unsigned long lastMs = 0;
    static uint8_t next = 0;
    const bool noCam = (!camLinkOnline || camOccluded);
    if (!noCam) {
        for (int i = 0; i < 4; i++) { slotLoadProbe[i] = -1; slotOpenStreak[i] = 0; slotPlugStreak[i] = 0; }
        return;
    }
    if (isEmergency || systemStopped || !relayCurrentlyClosed) return;
    const unsigned long now = millis();
    if (now - lastMs < LOAD_PROBE_PERIOD_MS / 4UL) return;   // moi lan chi do 1 o -> moi o ~3s/lan
    lastMs = now;
    const int i = next; next = (uint8_t)((next + 1) % 4);
    if (!isOccupied[i] || chargerBreathMode[i] || manualChargerPwm[i] >= 0) { slotOpenStreak[i] = 0; slotPlugStreak[i] = 0; return; }
    const int8_t pr = probeChargerLoad(i);
    if (pr < 0) return;   // Chua chac: KHONG suy ra da cam (an toan), khong cat o dang sac
    const bool loaded = pr == 1;
    const int8_t prev = slotLoadProbe[i];
    slotLoadProbe[i] = loaded ? 1 : 0;
    if (prev != slotLoadProbe[i]) {
        Serial.printf(">> [MOI][%s] Khong co Camera -> xung moi: %s\n", SLOT_IDS[i], loaded ? "CO TAI (mach kin)" : "HO MACH");
    }
    if (loaded) { slotOpenStreak[i] = 0; if (slotPlugStreak[i] < 255) slotPlugStreak[i]++; return; }
    slotPlugStreak[i] = 0;
    if (slotOpenStreak[i] < 255) slotOpenStreak[i]++;
    if (slotOpenStreak[i] >= 2 && slotApprovedForCharge[i]) {
        slotApprovedForCharge[i] = false;
        slotRampElapsedMs[i] = 0;
        setChargerPower(i, 0);
        Serial.printf(">> [MOI][%s] HO MACH 2 lan lien tiep -> NGAT PWM sac o nay (cho Camera xac nhan lai).\n", SLOT_IDS[i]);
    }
}

void loop() {
    const unsigned long now = millis();

    handleSerialInput();
    serviceBarrierServo();
    serviceFanKickstart();
    serviceChargerBreathing();
    serviceChargingRamp();
    serviceNoCamLoadProbe();
    serviceSessionResetOnLeave();

    #if ENABLE_LAN_EDGE_SYNC
        ensureLanUdpStarted();
        broadcastEspEdgeBeacon(false);
        handleLanUdpPackets();
    #endif

    #if ENABLE_ESPNOW_DISPLAY
        serviceEspNowDisplayBridge();
    #endif

    #if ENABLE_EMQX_MQTT
        ensureWifiAndMqtt();
        if (mqtt.connected()) {
            mqtt.loop();
        }
    #else
        ensureWifiConnected();
    #endif

    #if ENABLE_OLED_SH1106
        // OLED bi sut ap (servo D13, relay D22, quat D4, coi D33 keo dong) co the tu reset -> TAT man hinh nhung VAN tra ACK I2C,
        // nen kiem tra ACK 5 s khong phat hien duoc. Cach xu ly:
        //  (1) Sau MOI su kien keo dong (servo chay xong, relay/quat/coi doi trang thai) 0.6 s -> khoi tao lai OLED 1 lan.
        //  (2) Dinh ky OLED_REFRESH_MS gui lai chuoi khoi tao + ve lai (khong xoa trang) -> man tu tat se tu sang lai.
        static unsigned long oledReinitForServoMs = 0;
        static unsigned long oledPowerEventMs = 0, oledPowerEventDoneMs = 0, oledLastRefreshMs = 0;
        static int8_t prevRelayOn = -1, prevFanOn = -1, prevBuzzerOn = -1;
        const int8_t relayOnNow = relayCurrentlyClosed ? 1 : 0, fanOnNow = (effectiveFanPct > 0) ? 1 : 0, buzzOnNow = buzzerCurrentlyOn ? 1 : 0;
        if ((prevRelayOn >= 0 && relayOnNow != prevRelayOn) || (prevFanOn >= 0 && fanOnNow != prevFanOn) ||
            (prevBuzzerOn >= 0 && buzzOnNow != prevBuzzerOn)) {
            oledPowerEventMs = now;
        }
        prevRelayOn = relayOnNow; prevFanOn = fanOnNow; prevBuzzerOn = buzzOnNow;
        if (oledReady && !servoActive && servoLastActiveMs > 0 && servoLastActiveMs != oledReinitForServoMs &&
            (now - servoLastActiveMs) >= 600UL) {
            oledReinitForServoMs = servoLastActiveMs;
            oledPowerEventMs = 0;
            if (oledSoftReinit()) { renderOledStatus(); oledLastRefreshMs = now; }
        } else if (oledReady && oledPowerEventMs > 0 && oledPowerEventMs != oledPowerEventDoneMs &&
                   (now - oledPowerEventMs) >= 600UL) {
            oledPowerEventDoneMs = oledPowerEventMs;
            if (oledSoftReinit()) { renderOledStatus(); oledLastRefreshMs = now; }
        } else if (oledReady && !servoActive && (now - oledLastRefreshMs) >= OLED_REFRESH_MS) {
            oledLastRefreshMs = now;
            if (oledSoftReinit()) renderOledStatus();
        }
        // Tu dong phat hien cam nong & kiem tra suc khoe I2C OLED moi 5s (non-blocking < 2ms)
        static unsigned long lastOledRetryMs = 0;
        if (now - lastOledRetryMs >= 5000UL) {
            lastOledRetryMs = now;
            if (!oledReady) {
                const uint8_t probeAddrs[2] = {0x3C, 0x3D};
                for (int i = 0; i < 2; i++) {
                    Wire.beginTransmission(probeAddrs[i]);
                    if (Wire.endTransmission() == 0) {
                        if (initOledDisplay()) renderOledStatus();
                        break;
                    }
                }
            } else {
                // Neu bi long day hoac sut ap tam thoi -> danh dau de chu ky sau tu khoi tao lai
                Wire.beginTransmission(oledI2cAddr);
                if (Wire.endTransmission() != 0) {
                    oledReady = false;
                    Serial.println("[OLED] Mat ACK I2C tam thoi -> se tu khoi phuc sau 5s...");
                }
            }
        }
    #endif

    if (now - lastCycleMs >= CYCLE_INTERVAL_MS) {
        lastCycleMs = now;
        runSystemCycle();
        // Event-Driven: neu co thay doi o/Relay/Barie/PCCC -> ban len Hub/EMQX ngay lap tuc (0ms cho nhip!)
        String curSig = computeEventSignature();
        if (curSig != lastEventSig) {
            lastMqttPubMs = now;
            publishStatusNow();
        }
    }

    #if ENABLE_EMQX_MQTT
        const unsigned long nowPub = millis();
        if (mqtt.connected() && nowPub - lastMqttPubMs >= MQTT_PUB_INTERVAL_MS) {
            lastMqttPubMs = nowPub;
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
