// 9. BO DEM AN TOAN 15s & DONG GOI JSON TRANG THAI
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

// Giu quat MANH 100% sau khi vuot nguong nguy hiem cho toi khi nhiet do/khi gas ve muc AN TOAN:
// kich hoat khi P0 (>=60C / RoR / gas nguy hiem), >=50C hoac gas >= GAS_HIGH_PCT;
// chi nha khi TAT CA dau do < TEMP_WARN_LIMIT va gas < GAS_WARN_PCT lien tuc 15 giay
void updateFanCooldownLatch() {
    const bool trigger = sensorEmergency || p0SafetyLatched || manualEmergency ||
                         (safetyTempValid && safetyMaxTempC >= TEMP_HIGH_LIMIT) ||
                         gasPct >= GAS_HIGH_PCT;
    if (trigger) {
        if (!fanCooldownLatched) Serial.println("[FAN] Vuot nguong nguy hiem -> giu quat 100% den khi an toan.");
        fanCooldownLatched = true;
        fanCooldownSafeSinceMs = 0;
        return;
    }
    if (!fanCooldownLatched) return;
    const bool safeNow = safetyTempValid && safetyMaxTempC < TEMP_WARN_LIMIT && gasPct < GAS_WARN_PCT;
    if (!safeNow) {
        fanCooldownSafeSinceMs = 0;
        return;
    }
    if (fanCooldownSafeSinceMs == 0) fanCooldownSafeSinceMs = millis();
    if (millis() - fanCooldownSafeSinceMs >= SAFE_STABLE_MS) {
        fanCooldownLatched = false;
        fanCooldownSafeSinceMs = 0;
        Serial.println("[FAN] Nhiet do/khi gas da an toan -> tra quat ve che do binh thuong.");
    }
}

void updateResetSafetyTimer() {
    const bool belowResetThresh = (!sensorEmergency && !camPcccAlarm && (!safetyTempValid || safetyMaxTempC < TEMP_WARN_LIMIT) && gasPct < GAS_WARN_PCT);
    if (belowResetThresh) {
        if (safeForResetNow) {
            resetWaitRemainMs = 0;
            return;
        }
        if (safeBelowSinceMs == 0) safeBelowSinceMs = millis();
        unsigned long elapsedSafe = millis() - safeBelowSinceMs;
        if (elapsedSafe >= SAFE_STABLE_MS) {
            safeForResetNow = true;
            resetWaitRemainMs = 0;
        } else {
            safeForResetNow = false;
            resetWaitRemainMs = SAFE_STABLE_MS - elapsedSafe;
        }
    } else {
        safeBelowSinceMs = 0;
        safeForResetNow = false;
        resetWaitRemainMs = SAFE_STABLE_MS;
    }
}

#if ENABLE_ESPNOW_DISPLAY
extern bool          espNowPeerPaired;
extern unsigned long lastEspNowPeerRxMs;
extern bool          espNowMasterMqttOk;
extern uint8_t       espNowPeerDispType;
#endif

uint16_t udpDebugPadBytes = 0;
uint32_t udpFragSentCount = 0;   // so ban tin > 1400 byte da gui qua socket lwIP
// ---------------------------------------------------------------------------
// Ban tin UDP toi gian cho Camera/Hub (danh dau "c":1). Quy uoc: truong VANG MAT = gia tri mac dinh
//   o: occupied=false status=EMPTY alignment=NONE cable=NONE tempActive=false tempOk=true ultraOk=true
//      chargePower=0, tempFault/senseFault/locked/ultraOor=false, tempC/distCm=null
//   tong: gas_ok=true camFusion/camOccluded/latched/edgePaired/espNow*=false tripSources=0
// Truong chi Web dung (soc, targetSoc, confirmSec, quat tay, coi...) chi gui qua MQTT.
// Kich ban xau nhat (4 o cung loi cam bien + chuoi uu tien dai) ~1 200 byte < 1 400.
// ---------------------------------------------------------------------------
String buildUdpStatusJson() {
    const char* relayStr = isEmergency ? "TRIPPED" : (relayCurrentlyClosed ? "ON" : "OFF");
    const char* gateStr  = isEmergency ? "OPEN" : (manualBarrierOpen ? "OPEN" : "CLOSED");
    String reason = activePriorityReason;
    if (reason.length() > 40) reason = reason.substring(0, 37) + "...";
    bool anyLiveTemp = anyTempProbeActive;
    float topTempC = maxTempC;
    if (!anyLiveTemp) {
        topTempC = -50.0f;
        for (int i = 0; i < 4; i++) if (slotLiveTempOk[i]) { anyLiveTemp = true; if (slotLiveTempC[i] > topTempC) topTempC = slotLiveTempC[i]; }
    }
    String j;
    j.reserve(1300);
    j += "{\"board\":\"ESP32\",\"c\":1,";
    if (udpDebugPadBytes > 0) { j += "\"pad\":\""; for (uint16_t k = 0; k < udpDebugPadBytes; k++) j += 'x'; j += "\","; }
    if (WiFi.status() == WL_CONNECTED) j += "\"localIp\":\"" + WiFi.localIP().toString() + "\",";
    #if ENABLE_LAN_EDGE_SYNC
    j += "\"lanPort\":" + String(LAN_UDP_PORT) + ",\"syncSeq\":" + String(lastSyncSeq) + ",";
    if (camEdgePort > 0 && (millis() - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS) j += "\"edgePaired\":true,";
    #endif
    #if ENABLE_ESPNOW_DISPLAY
    const bool masterLinkNow = espNowPeerPaired && ((millis() - lastEspNowPeerRxMs) <= ESPNOW_PEER_TIMEOUT_MS);
    if (masterLinkNow) j += "\"espNowMasterPaired\":true,";
    if (masterLinkNow && espNowMasterMqttOk) j += "\"espNowMasterWebOk\":true,";
    #endif
    if (anyLiveTemp) j += "\"temperature\":" + String(topTempC, 1) + ",";
    j += "\"gas_pct\":" + String(gasPct) + ",";
    if (!gasSensorOk) j += "\"gas_ok\":false,";
    j += "\"parked_count\":" + String(parkedCount) + ",";
    if (camLinkOnline) j += "\"camFusion\":true,";
    if (camOccluded) j += "\"camOccluded\":true,";
    if (tripSources) j += "\"tripSources\":" + String(tripSources) + ",";
    j += "\"state\":\"" + currentFsmState + "\",\"priorityLevel\":\"" + activePriorityLevel + "\",";
    if (reason.length()) j += "\"priorityReason\":\"" + jsonEscape(reason) + "\",";
    if (isEmergency) j += "\"latched\":true,";
    j += "\"actuators\":{\"relay\":\"" + String(relayStr) + "\",\"fanLevel\":" + String(effectiveFanPct) + ",\"gate\":\"" + String(gateStr) + "\"},";
    j += "\"slots\":[";
    for (int i = 0; i < 4; i++) {
        if (i > 0) j += ",";
        const bool charging = isSlotActivelyCharging(i);
        const char* st = !isOccupied[i] ? "EMPTY" : (charging ? "CHARGING" : "PARKED");
        const char* cb = "NONE";
        if (charging) cb = "CONNECTED";
        else if (camLinkOnline && !camOccluded) {
            if (camCableCode[i] == 2 || camCableConnected[i]) cb = "CONNECTED";
            else if (camCableCode[i] == 1) cb = "IN_SLOT_UNPLUGGED";
        } else if (isOccupied[i] && slotLoadProbe[i] >= 0) cb = (slotLoadProbe[i] == 1) ? "CONNECTED" : "IN_SLOT_UNPLUGGED";
        const char* al = "NONE";
        if (isOccupied[i] || (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])) {
            if (slotApprovedForCharge[i] || slotAlignLatched[i]) al = "ALIGNED";
            else if (camLinkOnline && !camOccluded) al = (camAlignCode[i] == 2) ? "TILTED" : ((camAlignCode[i] == 3 || !camAligned[i]) ? "MISALIGNED" : "ALIGNED");
            else al = "ALIGNED";
        }
        const bool ultraOkNow = (i < ACTIVE_ULTRASONIC_COUNT) && !slotUltraFault[i];
        const bool tempOkNow  = slotLiveTempOk[i] && !slotTempFault[i];
        const float dispTemp  = tempProbeActive[i] ? temperatures[i] : slotLiveTempC[i];
        j += "{\"id\":\"" + String(SLOT_IDS[i]) + "\"";
        if (isOccupied[i]) j += ",\"occupied\":true";
        if (strcmp(st, "EMPTY") != 0) j += ",\"status\":\"" + String(st) + "\"";
        if (strcmp(al, "NONE") != 0) j += ",\"alignment\":\"" + String(al) + "\"";
        if (strcmp(cb, "NONE") != 0) j += ",\"cable\":\"" + String(cb) + "\"";
        if (tempProbeActive[i]) j += ",\"tempActive\":true";
        if (tempOkNow) j += ",\"tempC\":" + String(dispTemp, 1); else j += ",\"tempOk\":false";
        if (slotTempFault[i]) j += ",\"tempFault\":true";
        if (isSlotSensorBlind(i)) j += ",\"senseFault\":true";
        if (isSlotLocked(i)) j += ",\"locked\":true";
        if (ultraOkNow) j += ",\"distCm\":" + String(distances[i], 1); else j += ",\"ultraOk\":false";
        if (slotUltraOutOfRange[i] && ultraOkNow) j += ",\"ultraOor\":true";
        if (ultraXtalkFault[i]) j += ",\"xtalk\":true";
        if (chargingPower[i] > 0) j += ",\"chargePower\":" + String(chargingPower[i]);
        if (isOccupied[i] && slotChargeFull[i]) j += ",\"full\":true";                                   // -> CHARGED
        if (slotStopReason[i] != STOP_NONE) j += ",\"stop\":\"" + String(STOP_REASON_STR[slotStopReason[i]]) + "\"";   // -> DISCHARGED
        j += "}";
    }
    j += "]}";
    if (j.length() > UDP_STATUS_MAX_BYTES) {
        static unsigned long lastWarnMs = 0;
        if (millis() - lastWarnMs > 10000UL) {
            lastWarnMs = millis();
            Serial.printf("[UDP] Ban tin %u byte > %u -> gui qua socket lwIP chia manh (da gui %lu goi lon)\n",
                          (unsigned)j.length(), (unsigned)UDP_STATUS_MAX_BYTES, (unsigned long)udpFragSentCount);
        }
    }
    return j;
}

String buildStatusJson(bool compactForUdp = false) {
    updateResetSafetyTimer();
    if (compactForUdp) return buildUdpStatusJson();
    const char* relayStr = isEmergency ? "TRIPPED" : (relayCurrentlyClosed ? "ON" : "OFF");
    const char* gateStr  = isEmergency ? "OPEN" : (manualBarrierOpen ? "OPEN" : "CLOSED");

    String prioReason = activePriorityReason;

    // Nhiet do tong quat: uu tien max o dang sac/do, neu trong thi dung max nhiet do song cua 4 dau do DS18B20
    bool anyLiveTemp = anyTempProbeActive;
    float topTempC = maxTempC;
    if (!anyLiveTemp) {
        topTempC = -50.0f;
        for (int i = 0; i < 4; i++) {
            if (slotLiveTempOk[i]) {
                anyLiveTemp = true;
                if (slotLiveTempC[i] > topTempC) topTempC = slotLiveTempC[i];
            }
        }
    }
    bool allTempSensorsOk = (faultedSlotCount == 0);
    for (int i = 0; i < 4; i++) {
        if (!slotLiveTempOk[i]) allTempSensorsOk = false;
    }

    String j;
    j.reserve(2200);
    j += "{\"board\":\"ESP32\",";
    ensureSepcsIdentity();
    // Ban tin day du cho Web (MQTT). Ban tin UDP rut gon: buildUdpStatusJson()
    j += "\"protocolVersion\":3,\"deviceBootId\":\"" + String(sepcsCommands.boot) + "\",\"deviceSeq\":" + String(++sepcsDeviceSeq) + ",\"lastCommandSeq\":" + String(sepcsHighestText()) + ",";
    j += "\"profile\":\"ESP32_REAL_BOARD\",";
    j += "\"uptime_ms\":" + String(millis()) + ",";
    if (WiFi.status() == WL_CONNECTED) {
        j += "\"localIp\":\"" + WiFi.localIP().toString() + "\",";
    }
    #if ENABLE_LAN_EDGE_SYNC
    const bool camEdgePaired = (camEdgePort > 0 && (millis() - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS);
    j += "\"lanPort\":" + String(LAN_UDP_PORT) + ",";
    j += "\"syncSeq\":" + String(lastSyncSeq) + ",";
    j += "\"edgePaired\":" + String(camEdgePaired ? "true" : "false") + ",";
    j += "\"edgePeer\":\"" + jsonEscape(camEdgePaired ? String("camera_vision") : lastEdgePeerRole) + "\",";
    #endif
    #if ENABLE_ESPNOW_DISPLAY
    const bool masterLinkNow = espNowPeerPaired && ((millis() - lastEspNowPeerRxMs) <= ESPNOW_PEER_TIMEOUT_MS);
    j += "\"espNowMasterPaired\":" + String(masterLinkNow ? "true" : "false") + ",";
    j += "\"espNowMasterWebOk\":" + String((masterLinkNow && espNowMasterMqttOk) ? "true" : "false") + ",";
    j += "\"espNowDispType\":" + String((unsigned)espNowPeerDispType) + ",";
    #endif
    j += "\"adc_max\":" + String(GAS_ADC_MAX) + ",";
    j += "\"temperature\":" + (anyLiveTemp ? String(topTempC, 1) : String("null")) + ",";
    j += "\"temp_ok\":" + String(allTempSensorsOk ? "true" : "false") + ",";
    j += "\"gas_adc\":" + String(gasValue) + ",";
    j += "\"gas_pct\":" + String(gasPct) + ",";
    j += "\"gas_ok\":" + String(gasSensorOk ? "true" : "false") + ",";
    j += "\"parked_count\":" + String(parkedCount) + ",";
    j += "\"camFusion\":" + String(camLinkOnline ? "true" : "false") + ",";
    j += "\"camOccluded\":" + String(camOccluded ? "true" : "false") + ",";
    j += "\"camDerate50\":" + String((!camLinkOnline || camOccluded) ? "true" : "false") + ",";
    j += "\"tripSources\":" + String(tripSources) + ",";
    j += "\"state\":\"" + currentFsmState + "\",";
    j += "\"priorityLevel\":\"" + activePriorityLevel + "\",";
    j += "\"priorityReason\":\"" + jsonEscape(prioReason) + "\",";
    j += "\"latched\":" + String(isEmergency ? "true" : "false") + ",";
    j += "\"safe_for_reset\":" + String(safeForResetNow ? "true" : "false") + ",";
    j += "\"reset_wait_ms\":" + String(resetWaitRemainMs) + ",";
    j += "\"actuators\":{";
    j += "\"relay\":\"" + String(relayStr) + "\",";
    j += "\"relayMode\":\"" + String(manualRelayMode < 0 ? "AUTO" : (manualRelayMode ? "ON" : "OFF")) + "\",";
    j += "\"fanLevel\":" + String(effectiveFanPct) + ",";
    j += "\"fanMode\":\"" + String(manualFanLevel < 0 ? "AUTO" : "MANUAL") + "\",\"fanSet\":" + String(manualFanLevel) + ",";
    j += "\"buzzer\":\"" + String(buzzerCurrentlyOn ? "ON" : "OFF") + "\",";
    j += "\"gate\":\"" + String(gateStr) + "\"},";
    j += "\"slots\":[";
    for (int i = 0; i < 4; i++) {
        if (i > 0) j += ",";
        const char* st = !isOccupied[i] ? "EMPTY" : (isSlotActivelyCharging(i) ? "CHARGING" : "PARKED");
        const char* cb = "NONE";
        if (isSlotActivelyCharging(i)) {
            cb = "CONNECTED";
        } else if (camLinkOnline && !camOccluded) {
            if (camCableCode[i] == 2 || camCableConnected[i]) cb = "CONNECTED";
            else if (camCableCode[i] == 1) cb = "IN_SLOT_UNPLUGGED";
        } else if (isOccupied[i] && slotLoadProbe[i] >= 0) {
            cb = (slotLoadProbe[i] == 1) ? "CONNECTED" : "IN_SLOT_UNPLUGGED";   // Khong co Camera: theo xung moi
        }
        const char* al = "NONE";
        if (isOccupied[i] || (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])) {
            if (slotApprovedForCharge[i] || slotAlignLatched[i]) {
                al = "ALIGNED";
            } else if (camLinkOnline && !camOccluded) {
                if (camAlignCode[i] == 2) al = "TILTED";
                else if (camAlignCode[i] == 3 || !camAligned[i]) al = "MISALIGNED";
                else al = "ALIGNED";
            } else {
                al = "ALIGNED";
            }
        }
        const bool hasUltra = (i < ACTIVE_ULTRASONIC_COUNT);
        const bool ultraOkNow = hasUltra && !slotUltraFault[i];
        const bool tempOkNow  = slotLiveTempOk[i] && !slotTempFault[i];
        const float dispTemp  = tempProbeActive[i] ? temperatures[i] : slotLiveTempC[i];
        const uint32_t slotConfirmTargetMs =
            (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])
                ? PARK_FAST_DUAL_CONFIRM_MS
                : PARK_CONFIRM_MS;
        j += "{\"id\":\"" + String(SLOT_IDS[i]) + "\",";
        j += "\"occupied\":" + String(isOccupied[i] ? "true" : "false") + ",";
        j += "\"status\":\"" + String(st) + "\",";
        j += "\"alignment\":\"" + String(al) + "\",";
        j += "\"cable\":\"" + String(cb) + "\",";
        j += "\"tempActive\":" + String(tempProbeActive[i] ? "true" : "false") + ",";
        if (tempOkNow) {
            j += "\"tempC\":" + String(dispTemp, 1) + ",";
        } else {
            j += "\"tempC\":null,";
        }
        j += "\"tempOk\":" + String(tempOkNow ? "true" : "false") + ",";
        if (slotTempFault[i]) j += "\"tempFault\":true,";   // Loi cam bien nhiet
        if (isSlotSensorBlind(i)) j += "\"senseFault\":true,"; // HC-SR04 loi + mat/che Camera
        if (isSlotLocked(i)) j += "\"locked\":true,";          // O bi KHOA -> Camera khong mo barie cho xe VAO o nay
        j += "\"ror\":" + String(tempProbeActive[i] ? tempRates[i] : 0.0f, 2) + ",";
        if (ultraOkNow) {
            j += "\"distCm\":" + String(distances[i], 1) + ",";
        } else {
            j += "\"distCm\":null,";
        }
        j += "\"ultraOk\":" + String(ultraOkNow ? "true" : "false") + ",";
        if (slotUltraOutOfRange[i] && ultraOkNow) {
            j += "\"ultraOor\":true,";
        }
        if (ultraXtalkFault[i]) {
            j += "\"xtalk\":true,\"xtalkFrom\":\"" + String(ultraXtalkFrom[i] >= 0 ? SLOT_IDS[ultraXtalkFrom[i]] : "?") + "\",";
        }
        j += "\"xtalkPct\":" + String((int)roundf(ultraXtalkRate[i] * 100.0f)) + ",";
        j += "\"confirmSec\":" + String(parkConfirmSec[i]) + ",";
        j += "\"confirmTargetSec\":" + String(slotConfirmTargetMs / 1000UL) + ",";
        j += "\"alignBlocked\":" + String(isSlotAlignBlocked(i) ? "true" : "false") + ",";
        j += "\"occludedBlocked\":" + String(isSlotOccludedBlocked(i) ? "true" : "false") + ",";
        j += "\"targetSoc\":" + String((unsigned)slotTargetSoc[i]) + ",";
        if (slotChargeSessionInit[i]) {
            j += "\"soc\":" + String((int)constrain((int)roundf(slotSocPct[i]), 0, 100)) + ",";
            if (slotChargeFull[i]) j += "\"chargeFull\":true,";
            if (slotStopReason[i] != STOP_NONE) j += "\"stopReason\":\"" + String(STOP_REASON_STR[slotStopReason[i]]) + "\",";
            if (isSlotActivelyCharging(i) && !slotChargeFull[i]) {
                const bool drt = (!camLinkOnline || camOccluded) || (tempProbeActive[i] && !slotTempFault[i] && temperatures[i] >= TEMP_WARN_LIMIT);
                uint16_t tTaper, tFull; float socTaper;
                predictChargeEta(i, drt, tTaper, tFull, socTaper);
                j += "\"etaTaperSec\":" + String((unsigned)tTaper) + ",\"etaFullSec\":" + String((unsigned)tFull) + ",";
            }
        }
        j += "\"chargePower\":" + String(chargingPower[i]) + "}";
    }
    j += "]}";
    return j;
}

