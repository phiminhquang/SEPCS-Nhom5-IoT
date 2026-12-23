// 9. DONG GOI & DAY TRANG THAI LEN EMQX CLOUD / WEB SEPCS
static const char* fsmCodeToStr(uint8_t code) {
    switch (code) {
        case 1: return "WARNING";
        case 2: return "TRIPPED";
        case 3: return "FAULT";
        case 4: return "STOPPED";
        default: return "NORMAL";
    }
}

static const char* alignCodeToStr(uint8_t code) {
    switch (code) {
        case 1: return "ALIGNED";
        case 2: return "TILTED";
        case 3: return "MISALIGNED";
        default: return "NONE";
    }
}

static const char* cableCodeToStr(uint8_t code) {
    switch (code) {
        case 1: return "IN_SLOT_UNPLUGGED";
        case 2: return "CONNECTED";
        default: return "NONE";
    }
}

static const char* getDisplayKindShortName() {
    switch (displayKind) {
        case DISP_OLED_SSD1306: return "OLED_SSD1306";
        case DISP_OLED_SH1106:  return "OLED_SH1106";
        case DISP_LCD_1602:     return "LCD_1602";
        default:                return "NONE";
    }
}

static void formatDisplayInfo(char* out, size_t cap) {
    if (displayKind == DISP_NONE) {
        snprintf(out, cap, "NONE");
    } else {
        snprintf(out, cap, "%s@0x%02X", getDisplayKindShortName(), (unsigned)displayAddr);
    }
}

static const char* getActivePinsLabel() {
    if (activeSdaPin == 12 && activeSclPin == 14) return "D6/D5";
    if (activeSdaPin == 14 && activeSclPin == 12) return "D5/D6";
    if (activeSdaPin == 4  && activeSclPin == 5)  return "D2/D1";
    if (activeSdaPin == 5  && activeSclPin == 4)  return "D1/D2";
    return "I2C";
}

static uint32_t computeLiveStatusHash() {
    const SepcsEspNowStatus& st = liveStatus;
    uint32_t h = 2166136261u;
    auto mix = [&](uint8_t b) { h ^= b; h *= 16777619u; };
    mix(st.priorityNum);
    mix(st.fsmCode);
    mix(st.parkedCount);
    mix(st.systemFlags);
    mix(st.gasPct);
    mix(st.fanPct);
    for (int i = 0; i < 4; i++) {
        mix(st.slots[i].flags);
        mix(st.slots[i].flags2);
        mix(st.slots[i].confirmSec);
        mix((uint8_t)(st.slots[i].chargePct / 5));
        mix((uint8_t)(st.slots[i].socPct == 255 ? 255 : (st.slots[i].socPct / 5)));
    }
    return h;
}

static void publishMasterStatusToWeb(bool forceLog) {
    if (!mqtt.connected() || !hasValidData || !espNowLocked) return;

    const SepcsEspNowStatus& st = liveStatus;
    const bool isEmerg     = (st.systemFlags & (1 << 0)) != 0;
    const bool safeReset   = (st.systemFlags & (1 << 1)) != 0;
    const bool relayOn     = (st.systemFlags & (1 << 2)) != 0;
    const bool barOpen     = (st.systemFlags & (1 << 3)) != 0;
    const bool buzzerOn    = (st.systemFlags & (1 << 4)) != 0;
    const bool camOn       = (st.systemFlags & (1 << 5)) != 0;
    const bool camOcc      = (st.systemFlags & (1 << 6)) != 0;
    const bool edgePaired  = (st.systemFlags & (1 << 7)) != 0;
    const bool gasOk       = (st.netFlags & (1 << 3)) != 0;
    // ESP-NOW v3: 4 bit cao = nguon ngat P0 (1 thu cong, 2 camera bao chay, 4 nhiet, 8 khi). Bo cu de 0 = chua ro.
    const unsigned tripSources = (unsigned)(st.netFlags >> 4) & 0x0F;

    // Tim nhiet do cao nhat (uu tien o dang sac, neu trong thi lay max 4 dau do song)
    bool hasTopT = (st.netFlags & (1 << 2)) != 0 && st.maxTempX10 > -500;
    float topT = hasTopT ? (st.maxTempX10 / 10.0f) : -50.0f;
    bool allTempOk = true;
    for (int i = 0; i < 4; i++) {
        const bool tOk = ((st.slots[i].flags & (1 << 4)) != 0) && ((st.slots[i].flags & (1 << 3)) == 0);
        if (!tOk) allTempOk = false;
        if (!hasTopT && tOk && st.slots[i].tempX10 > -500) {
            float ti = st.slots[i].tempX10 / 10.0f;
            if (ti > topT) topT = ti;
            hasTopT = true;
        }
    }

    char prioReason[64];
    if (isEmerg) {
        char why[56] = "";
        auto addWhy = [&](const char* t) {
            if (why[0]) strncat(why, " + ", sizeof(why) - strlen(why) - 1);
            strncat(why, t, sizeof(why) - strlen(why) - 1);
        };
        if (tripSources & 1) addWhy("Thu cong");
        if (tripSources & 2) addWhy("Camera bao chay");
        if (tripSources & 4) addWhy("Qua nhiet");
        if (tripSources & 8) addWhy("Khi gas");
        if (why[0]) snprintf(prioReason, sizeof(prioReason), "PCCC: %s", why);
        else        snprintf(prioReason, sizeof(prioReason), "CANH BAO PCCC — Ngat Relay, Mo Barie");
    } else if (st.priorityNum == 1) {
        snprintf(prioReason, sizeof(prioReason), "Loi cam bien / khoa bao ve");
    } else if (st.priorityNum == 2) {
        snprintf(prioReason, sizeof(prioReason), !camOn ? "Mat Camera AI - sieu am + xung moi, sac toi da 50%%" : camOcc ? "Camera AI bi che - sieu am + xung moi, sac toi da 50%%" : "Dang dong bo Camera AI / do lech");
    } else if (st.priorityNum == 3) {
        snprintf(prioReason, sizeof(prioReason), "Canh bao nhiet / khi gas cao");
    } else if (st.priorityNum == 4) {
        snprintf(prioReason, sizeof(prioReason), "Dieu khien thu cong");
    } else if (st.parkedCount == 0) {
        snprintf(prioReason, sizeof(prioReason), "Standby Zero-Power (0/4 xe)");
    } else {
        snprintf(prioReason, sizeof(prioReason), "An toan (%u/4 xe | %u/4 o trong)",
                 (unsigned)st.parkedCount, (unsigned)(4 - min<uint8_t>(4, st.parkedCount)));
    }

    char* buf = mqttPubBuf;
    const int bufCap = (int)sizeof(mqttPubBuf);
    int pos = 0;
    auto app = [&](const char* fmt, ...) {
        if (pos >= bufCap - 2) return;
        va_list ap;
        va_start(ap, fmt);
        int n = vsnprintf(buf + pos, (size_t)(bufCap - pos), fmt, ap);
        va_end(ap);
        if (n > 0) pos += min(n, bufCap - 1 - pos);
    };

    char slaveIp[20];
    snprintf(slaveIp, sizeof(slaveIp), "%u.%u.%u.%u",
             (unsigned)st.ipOctets[0], (unsigned)st.ipOctets[1],
             (unsigned)st.ipOctets[2], (unsigned)st.ipOctets[3]);

    const char* relayStr = isEmerg ? "TRIPPED" : (relayOn ? "ON" : "OFF");
    const char* gateStr  = isEmerg ? "OPEN" : (barOpen ? "OPEN" : "CLOSED");

    char dispInfo[24];
    formatDisplayInfo(dispInfo, sizeof(dispInfo));

    app("{\"board\":\"ESP32-SLAVE+ESP8266-MASTER\",\"profile\":\"ESP32_REAL_BOARD\",");
    app("\"protocolVersion\":3,\"deviceBootId\":\"%s\",\"deviceSeq\":%lu,\"lastCommandSeq\":%llu,",st.bootId,(unsigned long)st.seq,(unsigned long long)st.lastCommandSeq);
    app("\"uptime_ms\":%lu,\"localIp\":\"%s\",\"masterIp\":\"%s\",\"masterMac\":\"%s\",",
        (unsigned long)millis(), slaveIp, WiFi.localIP().toString().c_str(), WiFi.macAddress().c_str());
    app("\"masterChannel\":%u,\"masterDisplay\":\"%s\",\"masterPins\":\"%s\",",
        (unsigned)currentChannel, dispInfo, getActivePinsLabel());
    app("\"lanPort\":18892,\"syncSeq\":%lu,\"edgePaired\":%s,\"edgePeer\":\"camera_vision\",",
        (unsigned long)st.seq, edgePaired ? "true" : "false");
    app("\"espNowMaster\":true,\"espNowPaired\":true,\"adc_max\":3700,");
    if (hasTopT) app("\"temperature\":%.1f,", topT);
    else         app("\"temperature\":null,");
    app("\"temp_ok\":%s,\"gas_adc\":%u,\"gas_pct\":%u,\"gas_ok\":%s,",
        allTempOk ? "true" : "false", (unsigned)st.gasAdc, (unsigned)st.gasPct, gasOk ? "true" : "false");
    app("\"parked_count\":%u,\"camFusion\":%s,\"camOccluded\":%s,",
        (unsigned)st.parkedCount, camOn ? "true" : "false", camOcc ? "true" : "false");
    app("\"tripSources\":%u,\"camDerate50\":%s,", tripSources, (!camOn || camOcc) ? "true" : "false");
    app("\"state\":\"%s\",\"priorityLevel\":\"P%u\",\"priorityReason\":\"%s\",",
        fsmCodeToStr(st.fsmCode), (unsigned)st.priorityNum, prioReason);
    // resetWaitMs: bit0..13 = ms cho reset, bit14..15 = che do quat (0 TU DONG, 1 tay 0%, 2 tay 80%, 3 tay 100%)
    const unsigned fanModeCode = (unsigned)(st.resetWaitMs >> 14);
    const int fanSet = fanModeCode == 0 ? -1 : (fanModeCode == 1 ? 0 : (fanModeCode == 2 ? 80 : 100));
    app("\"latched\":%s,\"safe_for_reset\":%s,\"reset_wait_ms\":%u,",
        isEmerg ? "true" : "false", safeReset ? "true" : "false", (unsigned)(st.resetWaitMs & 0x3FFF));
    app("\"actuators\":{\"relay\":\"%s\",\"fanLevel\":%u,\"fanMode\":\"%s\",\"fanSet\":%d,\"buzzer\":\"%s\",\"gate\":\"%s\"},\"slots\":[",
        relayStr, (unsigned)st.fanPct, fanModeCode == 0 ? "AUTO" : "MANUAL", fanSet, buzzerOn ? "ON" : "OFF", gateStr);

    for (int i = 0; i < 4; i++) {
        const SepcsSlotCompact& s = st.slots[i];
        const bool occ         = (s.flags & (1 << 0)) != 0;
        const bool chg         = (s.flags & (1 << 1)) != 0;
        const bool alignBlk    = (s.flags & (1 << 2)) != 0;
        const bool tempFault   = (s.flags & (1 << 3)) != 0;
        const bool tempOk      = ((s.flags & (1 << 4)) != 0) && !tempFault;
        const bool ultraOk     = (s.flags & (1 << 5)) != 0;
        const bool occBlk      = (s.flags & (1 << 6)) != 0;
        const bool tempActive  = (s.flags & (1 << 7)) != 0;
        const uint8_t alCode   = (s.flags2 & 0x03);
        const uint8_t cbCode   = ((s.flags2 >> 2) & 0x03);
        const bool ultraOor    = (s.flags2 & (1 << 4)) != 0;
        const bool chargeFull  = (s.flags2 & (1 << 5)) != 0;
        const uint8_t tgtBits  = (uint8_t)((s.flags2 >> 6) & 0x03);
        const uint8_t tgtSoc   = (tgtBits == 1) ? 80 : ((tgtBits == 2) ? 90 : 100);

        const char* stStr = !occ ? "EMPTY" : (chg ? "CHARGING" : "PARKED");
        if (i > 0) app(",");
        app("{\"id\":\"A0%d\",\"occupied\":%s,\"status\":\"%s\",\"alignment\":\"%s\",\"cable\":\"%s\",\"tempActive\":%s,",
            i + 1, occ ? "true" : "false", stStr, alignCodeToStr(alCode), cableCodeToStr(cbCode),
            tempActive ? "true" : "false");
        if (tempOk && s.tempX10 > -500) app("\"tempC\":%.1f,", s.tempX10 / 10.0f);
        else                            app("\"tempC\":null,");
        app("\"tempOk\":%s,\"ror\":%.2f,", tempOk ? "true" : "false", s.rorX100 / 100.0f);
        if (ultraOk && !ultraOor && s.distMm != 0xFFFF) app("\"distCm\":%.1f,", s.distMm / 10.0f);
        else if (ultraOk && ultraOor)                   app("\"distCm\":200.0,\"ultraOor\":true,");
        else                                            app("\"distCm\":null,");
        app("\"ultraOk\":%s,\"confirmSec\":%u,\"confirmTargetSec\":%u,\"alignBlocked\":%s,\"occludedBlocked\":%s,\"targetSoc\":%u,",
            ultraOk ? "true" : "false", (unsigned)(s.confirmSec & 0x3F),
            (unsigned)(s.confirmTargetSec > 0 ? s.confirmTargetSec : 10),
            alignBlk ? "true" : "false", occBlk ? "true" : "false", (unsigned)tgtSoc);
        if (s.socPct <= 100) app("\"soc\":%u,", (unsigned)s.socPct);
        if (chargeFull)      app("\"chargeFull\":true,");
        static const char* const kStopStr[4] = {"", "MANUAL", "UNPLUG", "RELAY"};
        const uint8_t stopCode = (uint8_t)((s.confirmSec >> 6) & 0x03);
        if (stopCode && !chargeFull) app("\"stopReason\":\"%s\",", kStopStr[stopCode]);   // Toi da +23 B/o -> Web hien DISCHARGED
        // O bi KHOA (giong ESP32 isSlotLocked): loi nhiet, hoac HC-SR04 loi + mat/che Camera -> Web hien o khoa
        const bool senseFault = !ultraOk && (!camOn || camOcc);
        if (tempFault)  app("\"tempFault\":true,");
        if (senseFault) app("\"senseFault\":true,");
        if (tempFault || senseFault) app("\"locked\":true,");
        app("\"chargePower\":%u}", (unsigned)s.chargePct);
    }
    app("]}");
    lastPubBytes = pos;

    if (pos <= 2 || pos >= bufCap - 1 || buf[pos - 1] != '}') {
        mqttPubFailCount++;
        Serial.printf("[MASTER -> WEB] LOI JSON bi tran bo dem (%d/%dB) -> bo qua publish!\n", pos, bufCap);
        return;
    }

    String topic = String(MQTT_PREFIX) + "/status";
    if (mqtt.publish(topic.c_str(), buf, true)) {
        mqttPubCount++;
        lastMqttPubMs = millis();
        lastPubSigHash = computeLiveStatusHash();
        if (forceLog || mqttPubCount <= 2) {
            Serial.printf("[MASTER -> WEB] Published /status (%dB) | Xe=%u/4 | P%u | Heap=%uB\n",
                          pos, (unsigned)st.parkedCount, (unsigned)st.priorityNum, (unsigned)ESP.getFreeHeap());
        }
    } else {
        mqttPubFailCount++;
        if (forceLog) {
            Serial.printf("[MASTER -> WEB] Publish THAT BAI (%dB, state=%d, Heap=%uB)\n",
                          pos, mqtt.state(), (unsigned)ESP.getFreeHeap());
        }
    }
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
    (void)topic;
    if (!payload || length == 0) return;
    // Khong forward lenh noi bo chi danh cho Hub (vd: capture_misaligned)
    if (length >= 18) {
        String preview;
        preview.reserve(min<unsigned int>(length, 64));
        for (unsigned int i = 0; i < min<unsigned int>(length, 64); i++) preview += (char)payload[i];
        if (preview.indexOf("capture_misaligned") >= 0) return;
    }
    forwardControlCmdToSlave(payload, length);
}

