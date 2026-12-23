// 13. CHU KY QUET HE THONG
void runSystemCycle() {
    const unsigned long cycleNow = millis();

    // 1. DOC 4 SIEU AM HC-SR04 QUA BO LOC 3 TANG (5x BURST + MEDIAN-5 + ADAPTIVE EMA + DEADBAND 0.8cm)
    anyCarParked = false;
    parkedCount = 0;

    uint8_t ultraStatuses[4] = {ULTRA_OUT_OF_RANGE, ULTRA_OUT_OF_RANGE, ULTRA_OUT_OF_RANGE, ULTRA_OUT_OF_RANGE};
    float ultraFilteredCm[4] = {200.0f, 200.0f, 200.0f, 200.0f};
    measureAllUltrasonicFiltered3Stage(ultraStatuses, ultraFilteredCm);

    for (int i = 0; i < 4; i++) {
        if (i < ACTIVE_ULTRASONIC_COUNT) {
            float curCm = ultraFilteredCm[i];
            uint8_t uSt = ultraStatuses[i];
            if (uSt == ULTRA_OK_DIST) {
                ultraNoEchoStreak[i] = 0;
                slotUltraFault[i] = false;
                slotUltraOutOfRange[i] = false;
                ultraOorSinceMs[i] = 0;
                ultraLastValidCm[i] = curCm;
            } else if (uSt == ULTRA_OUT_OF_RANGE) {
                // Khong co tieng vong. O TRONG that tren sa ban van do duoc 32-37 cm hop le, nen "200" khi DANG co xe / dang xac nhan
                // la song tan xa tren than xe cong (do thuc 18/12) -> giu so hop le cuoi toi 6s, khong coi la o trong.
                ultraNoEchoStreak[i] = 0;
                slotUltraFault[i] = false;
                if (ultraOorSinceMs[i] == 0) ultraOorSinceMs[i] = cycleNow;
                const bool carContext = isOccupied[i] || parkHoldStartMs[i] > 0;
                if (carContext && ultraLastValidCm[i] < DIST_EMPTY_LIMIT &&
                    (cycleNow - ultraOorSinceMs[i]) < ULTRA_DROPOUT_HOLD_MS) {
                    slotUltraOutOfRange[i] = false;
                    curCm = ultraLastValidCm[i];
                } else if (!carContext && ultraLastValidCm[i] < 199.5f &&
                           (cycleNow - ultraOorSinceMs[i]) < ULTRA_OOR_CONFIRM_MS) {
                    // O trong mat vong ngan (< 1.8s): giu so hop le cuoi, khong nhay >200
                    slotUltraOutOfRange[i] = false;
                    curCm = ultraLastValidCm[i];
                } else {
                    slotUltraOutOfRange[i] = true;
                    curCm = 200.0f;
                }
            } else {
                // ULTRA_HW_FAULT: ECHO khong len HIGH ca 5 xung trong burst (dut day/mat 5V) hoac ket HIGH
                // Bo qua sut ap 5V tuc thoi trong 1.2s luc Servo D13 dang keo dong de khong nhay bao gia LOI HW SA!
                const bool inServoPowerGrace = servoActive || (servoLastActiveMs > 0 && (cycleNow - servoLastActiveMs) < 1200UL);
                if (inServoPowerGrace) {
                    curCm = distances[i];
                } else {
                    slotUltraOutOfRange[i] = false;
                    if (ultraNoEchoStreak[i] < 255) ultraNoEchoStreak[i]++;
                    if (ultraNoEchoStreak[i] >= 3) slotUltraFault[i] = true;
                }
            }
            distances[i] = curCm;

            const bool camTrustActive = (camLinkOnline && !camOccluded && hasCamOccupiedField);
            const bool dualCamAgree = (camTrustActive && camOccupied[i]);
            const bool camSaysEmpty = (camTrustActive && !camOccupied[i]);
            const uint32_t activeConfirmMs = dualCamAgree ? PARK_FAST_DUAL_CONFIRM_MS : PARK_CONFIRM_MS;

            if (slotUltraFault[i]) {
                // HC-SR04 LOI PHAN CUNG: bu nhan dien xe bang Camera AI
                // Khong co Camera tin cay -> giu nguyen trang thai cu
                parkHoldStartMs[i] = 0;
                parkDropStartMs[i] = 0;
                emptyHoldStartMs[i] = 0;
                if (camTrustActive) {
                    const bool prevOcc = isOccupied[i];
                    isOccupied[i] = camOccupied[i];
                    parkConfirmSec[i] = isOccupied[i] ? (uint16_t)(PARK_FAST_DUAL_CONFIRM_MS / 1000UL) : 0;
                    if (prevOcc != isOccupied[i]) {
                        Serial.printf("\n>> [CAM-BU][%s]: HC-SR04 loi -> Camera bao %s.\n",
                                      SLOT_IDS[i], isOccupied[i] ? "CO XE" : "O TRONG");
                    }
                    if (prevOcc && !isOccupied[i]) {
                        slotChargeAllowed[i] = true;
                        slotApprovedForCharge[i] = false;
                    }
                }
            } else if (!isOccupied[i]) {
                if (camSaysEmpty) {
                    parkHoldStartMs[i] = 0;
                    parkDropStartMs[i] = 0;
                    parkConfirmSec[i] = 0;
                } else if (distances[i] <= (dualCamAgree ? (DIST_EMPTY_LIMIT - 0.1f) : DIST_PARKED_LIMIT) ||
                           (dualCamAgree && slotUltraOutOfRange[i])) {
                    // Co Camera bao CO XE: uu tien Camera, sieu am chi can chua bao TRONG ro rang (< 22 cm).
                    // Mat tieng vong (>200 cm) trong khi Camera thay xe: song doi lech tren than xe (o trong luon do duoc ~30 cm)
                    // -> xac nhan theo Camera, khong coi la o trong.
                    parkDropStartMs[i] = 0;
                    if (parkHoldStartMs[i] == 0) parkHoldStartMs[i] = cycleNow;
                    unsigned long heldMs = cycleNow - parkHoldStartMs[i];
                    parkConfirmSec[i] = (uint16_t)min(activeConfirmMs / 1000UL, heldMs / 1000UL);
                    if (heldMs >= activeConfirmMs) {
                        isOccupied[i] = true;
                        emptyHoldStartMs[i] = 0;
                        parkConfirmSec[i] = (uint16_t)(activeConfirmMs / 1000UL);
                        Serial.printf("\n>> [%s]: O %s da dung <= %.1fcm du %lus -> XAC NHAN CO XE!\n",
                                      slotUltraOutOfRange[i] ? "CAM (SA mat vong)" : (dualCamAgree ? "DUAL-CONFIRM" : "HC-SR04"),
                                      SLOT_IDS[i],
                                      (double)DIST_PARKED_LIMIT,
                                      (unsigned long)(activeConfirmMs / 1000UL));
                    }
                } else if (parkHoldStartMs[i] > 0 && distances[i] < DIST_EMPTY_LIMIT) {
                    if (parkDropStartMs[i] == 0) parkDropStartMs[i] = cycleNow;
                    if ((cycleNow - parkDropStartMs[i]) >= 1800UL) {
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
                parkConfirmSec[i] = (uint16_t)(activeConfirmMs / 1000UL);
                // Uu tien Camera khi co: Camera bao CO XE thi sieu am dao dong / mat tieng vong KHONG lam roi xe.
                const bool ultraSaysEmpty = slotUltraOutOfRange[i] || (distances[i] >= DIST_EMPTY_LIMIT);
                const bool emptyCandidate = camSaysEmpty || (!dualCamAgree && ultraSaysEmpty);
                const uint32_t activeEmptyConfirmMs =
                    (camSaysEmpty && (slotUltraOutOfRange[i] || distances[i] > DIST_PARKED_LIMIT))
                        ? EMPTY_FAST_DUAL_CONFIRM_MS
                        : EMPTY_CONFIRM_MS;
                if (emptyCandidate) {
                    if (emptyHoldStartMs[i] == 0) emptyHoldStartMs[i] = cycleNow;
                    if ((cycleNow - emptyHoldStartMs[i]) >= activeEmptyConfirmMs) {
                        isOccupied[i] = false;
                        parkHoldStartMs[i] = 0;
                        emptyHoldStartMs[i] = 0;
                        parkConfirmSec[i] = 0;
                        slotChargeAllowed[i] = true;
                        slotApprovedForCharge[i] = false;
                        // Loi cam bien nhiet GIU KHOA o (khong xoa khi xe roi o): chi tu mo khi DS18B20 doc tot lai 2 lan hoac lenh reset.
                        Serial.printf("\n>> [%s]: O %s da roi o (%.1fcm) -> XAC NHAN TRONG!\n",
                                      camSaysEmpty ? "CAM-EMPTY" : "HC-SR04",
                                      SLOT_IDS[i],
                                      (double)distances[i]);
                    }
                } else {
                    emptyHoldStartMs[i] = 0;
                }
            }

            #if ENABLE_LAN_EDGE_SYNC
                handleLanUdpPackets();
            #endif
            #if ENABLE_EMQX_MQTT
                if (mqtt.connected()) mqtt.loop();
            #endif
            serviceBarrierServo();
            serviceFanKickstart();
        } else {
            // O chua lap HC-SR04 vat ly (vd: A04 khi ACTIVE_ULTRASONIC_COUNT=3) -> dung Camera AI
            if (camLinkOnline && !camOccluded && hasCamOccupiedField) {
                bool prevOcc = isOccupied[i];
                isOccupied[i] = camOccupied[i];
                distances[i] = isOccupied[i] ? 3.0f : 200.0f;
                parkConfirmSec[i] = isOccupied[i] ? (uint16_t)(PARK_CONFIRM_MS / 1000UL) : 0;
                if (prevOcc && !isOccupied[i]) {
                    slotChargeAllowed[i] = true;
                    slotApprovedForCharge[i] = false;   // Loi nhiet van GIU KHOA o
                }
            } else if (!camLinkOnline) {
                distances[i] = 200.0f;
                isOccupied[i] = false;
                parkConfirmSec[i] = 0;
            }
        }

        if (isOccupied[i]) {
            anyCarParked = true;
            parkedCount++;
        } else if (isSlotAlignBlocked(i)) {
            parkedCount++;   // Xe do lech / cheo van tinh la co xe trong bai (vd 1/4)
        }
    }

    // 2. DOC NHIET DO & RoR (DS18B20 NON-BLOCKING)
    unsigned long now = millis();

    if (camLinkOnline && (now - lastCamSyncMs > CAM_LINK_TIMEOUT_MS)) {   // Mat Camera > CAM_LINK_TIMEOUT_MS (5s) -> Fail-Safe (giu xe dang sac 50%, chan xe moi)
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
    #if ENABLE_LAN_EDGE_SYNC
    if (camEdgePort > 0 && (now - lastCamEdgeRxMs > EDGE_PEER_TIMEOUT_MS)) {
        camEdgePort = 0;
        if (lastHubLanPort == 0) lastEdgePeerRole = "none";
    }
    if (lastHubLanPort > 0 && (now - lastHubLanRxMs > EDGE_PEER_TIMEOUT_MS)) {
        lastHubLanPort = 0;
    }
    #endif

    evaluateSlotApprovals();

    // Quet lien tuc ca 4 cam bien DS18B20
    bool needSafetyPoll[4] = {false, false, false, false};
    for (int i = 0; i < 4; i++) {
        needSafetyPoll[i] = slotApprovedForCharge[i] || isOccupied[i] || isEmergency || p0SafetyLatched || slotTempFault[i];
        if (!needSafetyPoll[i]) {
            tempProbeActive[i] = false;
            tempRates[i] = 0.0f;
            wasProbeActive[i] = false;
            rorSpikeStreak[i] = 0;
        }
    }

    if (!tempConversionPending) {
        tempSensors.requestTemperatures();
        tempConversionStartMs = millis();
        tempConversionPending = true;
    } else if ((millis() - tempConversionStartMs) >= DS18B20_CONV_MS) {
        const int busDevCount = tempSensors.getDeviceCount();
        anyTempProbeActive = false;
        maxTempC = -50.0f;
        for (int i = 0; i < 4; i++) {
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
                slotRawTempC[i] = t;
                if (tcalSamplesLeft > 0) { tcalAcc[i] += t; tcalCnt[i]++; }
                t += tempOffsetC[i];
                slotLiveTempC[i] = t;
                slotLiveTempOk[i] = true;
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
                } else {
                    temperatures[i] = t;
                }
            } else {
                tempGoodStreak[i] = 0;
                if (tempBadStreak[i] < 255) tempBadStreak[i]++;
                if (tempBadStreak[i] >= 3) {
                    slotLiveTempOk[i] = false;
                    if (needSafetyPoll[i]) {
                        slotTempFault[i] = true;
                        slotApprovedForCharge[i] = false;
                    }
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

        serviceTempCalibration();

        tempSensors.requestTemperatures();
        tempConversionStartMs = millis();
        tempConversionPending = true;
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

    // 3. DOC GAS MQ-2 (TRUNG BINH 8 MAU + TRUNG VI 5 LAN, QUA CHIA AP 10k / (10k + 5.1k) -> 0..GAS_ADC_MAX)
    gasValue = updateGasFiltered(readGasAdcAveraged());
    gasPct   = constrain((gasValue * 100) / GAS_ADC_MAX, 0, 100);

    // 4. DANH GIA AN TOAN PCCC (them GAS_HOLD_MS=1.5s tu BenchParking.ino chong nhieu xung gia MQ-2)
    bool dangerOverheat = false;
    warmOverheat = false;
    heatTripTempMask = 0;
    heatTripRorMask = 0;

    // Nguong nhiet ap dung cho MOI dau do dang doc hop le
    // Truoc day chi xet o co xe/dang sac -> dot nong dau do o trong thi OLED/Web hien >= 40C nhung quat van 0%.
    safetyTempValid = false;
    safetyMaxTempC  = -50.0f;
    for (int i = 0; i < 4; i++) {
        float tSafe = -100.0f;
        if (tempProbeActive[i]) {
            tSafe = temperatures[i];
            if (rorSpikeStreak[i] >= 2) { dangerOverheat = true; heatTripRorMask |= (uint8_t)(1 << i); }   // RoR chi tinh tren dau do dang theo doi lien tuc
        } else if (slotLiveTempOk[i] && !slotTempFault[i]) {
            tSafe = slotLiveTempC[i];
        } else {
            continue;
        }
        safetyTempValid = true;
        if (tSafe > safetyMaxTempC) safetyMaxTempC = tSafe;
        if (tSafe >= TEMP_DANGER_LIMIT) { dangerOverheat = true; heatTripTempMask |= (uint8_t)(1 << i); }
        if (tSafe >= TEMP_WARN_LIMIT)   warmOverheat = true;
    }
    bool gasDangerSustained = false;
    if (gasValue >= GAS_FIRE_LIMIT) {
        if (gasHighSinceMs == 0) gasHighSinceMs = now;
        if ((now - gasHighSinceMs) >= GAS_HOLD_MS) {
            gasDangerSustained = true;
        }
    } else {
        gasHighSinceMs = 0;
    }
    sensorEmergency = (gasDangerSustained || dangerOverheat);
    if (dangerOverheat)     tripSources |= TRIP_HEAT;
    if (gasDangerSustained) tripSources |= TRIP_GAS;
    if (sensorEmergency) {
        p0SafetyLatched = true;
        safeBelowSinceMs = 0;
    }
    logP0TripIfNew(now);
    updateResetSafetyTimer();
    updateFanCooldownLatch();

    // 5. THUC THI BO PHAN XU UU TIEN P0 -> P5 & CAP NHAT OLED
    applyOutputs();
    #if ENABLE_OLED_SH1106
        if (now - lastOledDrawMs >= 500UL) {
            lastOledDrawMs = now;
            renderOledStatus();
        }
    #endif

    if (currentFsmState != prevFsmState) {
        const String prevCopy = prevFsmState;
        prevFsmState = currentFsmState;
        publishStatusNow();
        #if ENABLE_SUPABASE_PUSH
        String reason = "[" + activePriorityLevel + "] " + activePriorityReason;
        pushSafetyEventToSupabase(prevCopy, currentFsmState, reason);
        #endif
    }

    // 6. IN BANG GIAM SAT TAI SERIAL MONITOR (gioi han 1 giay/lan tranh spam 4Hz)
    if (now - lastSerialLogMs >= 1000UL) {
        lastSerialLogMs = now;
        Serial.println("\n----------------- [ESP32 BOARD] BANG GIAM SAT -----------------");
        for (int i = 0; i < 4; i++) {
            const uint32_t targetSec = (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])
                ? (PARK_FAST_DUAL_CONFIRM_MS / 1000UL)
                : (PARK_CONFIRM_MS / 1000UL);
            String occLabel = isOccupied[i]
                ? String("[CO XE]")
                : (parkHoldStartMs[i] > 0
                    ? (String("[CHO ") + String(parkConfirmSec[i]) + "/" + String(targetSec) + "s]")
                    : String("[TRONG]"));
            String tempInfo = (slotTempFault[i] || !slotLiveTempOk[i])
                ? String("[LOI CAM BIEN]")
                : (tempProbeActive[i]
                    ? (String(temperatures[i], 1) + "°C (RoR: " + String(tempRates[i], 2) + ")")
                    : (String(slotLiveTempC[i], 1) + "°C [CHO]"));
            String distInfo = slotUltraFault[i]
                ? String("LOI HW SA")
                : (slotUltraOutOfRange[i]
                    ? String(">200cm OOR")
                    : (String(distances[i], 1) + "cm" + ((i < ACTIVE_ULTRASONIC_COUNT) ? "" : " CAM")));
            Serial.printf("O %d (%s): %-11s (%-9s) | T: %-18s | Den: %-3s %s\n",
                i + 1,
                SLOT_IDS[i],
                occLabel.c_str(),
                distInfo.c_str(),
                tempInfo.c_str(),
                (chargingPower[i] > 0) ? "BAT" : "TAT",
                (slotTempFault[i])          ? "-> [P1: KHOA O - LOI CAM BIEN NHIET!]" :
                (isSlotAlignBlocked(i))     ? "-> [P2: TU CHOI SAC - DO LECH/CHEO!]" :
                (isSlotOccludedBlocked(i))  ? (camLinkOnline ? "-> [P2: CHAN SAC MOI - CAMERA BI CHE!]" : "-> [P2: CHAN SAC MOI - MAT CAMERA!]") :
                (isSlotWaitingCamera(i))    ? "-> [P2: CHO DONG THUAN CAMERA AI]" :
                (chargerBreathMode[i])      ? (String("-> [PWM BREATH D") + String(PIN_CHARGER[i]) + "]").c_str() :
                (chargingPower[i] > 0)      ? (String("-> [PWM ") + String(chargingPower[i]) + "% D" + String(PIN_CHARGER[i]) + ((manualChargerPwm[i] >= 0) ? " TEST]" : " SAC]")).c_str()
                                            : "-> [TAT DEN SAC]");
        }

        Serial.printf(">> UU TIEN: [%s] %s\n",
            activePriorityLevel.c_str(),
            activePriorityReason.c_str());

        Serial.printf(">> TONG XE DANG DO: %d/4 xe | RELAY D22: %s\n",
            parkedCount,
            isEmergency ? "!!! CAT KHAN CAP PCCC !!!" :
            (relayCurrentlyClosed ? "DONG COM-NO (CAP NGUON NHANH LED SAC)" : "NGAT (Standby Zero-Power)"));

        Serial.printf(">> MQ-2 (D36): %d/%d (%d%%) %s | QUAT MOS (D4): %d%%\n",
            gasValue, GAS_ADC_MAX, gasPct,
            (gasValue >= GAS_FIRE_LIMIT) ? "[BAO DONG CHAY!]" : (!gasSensorOk ? "[CHAP CHON]" : "[Sach]"),
            effectiveFanPct);

        #if ENABLE_LAN_EDGE_SYNC
        const char* edgeLabel = (camEdgePort > 0 && (millis() - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS)
            ? "DIRECT-CAM-UDP" : "SCANNING-LAN";
        #else
        const char* edgeLabel = "OFF";
        #endif
        #if ENABLE_EMQX_MQTT
        const char* webLinkLabel = mqtt.connected() ? "EMQX:ONLINE" : "EMQX:OFFLINE";
        #else
        const bool masterAliveNow = espNowPeerPaired && ((millis() - lastEspNowPeerRxMs) <= ESPNOW_PEER_TIMEOUT_MS);
        const char* webLinkLabel = masterAliveNow ? (espNowMasterMqttOk ? "MASTER8266:WEB-OK" : "MASTER8266:LINK-OK") : "MASTER8266:CHO";
        #endif
        Serial.printf(">> BARIE (D13): %s (%u us, %s) | %s | CAM: %s | EDGE: %s\n",
            isEmergency ? "[MO THOAT HIEM - KHOA AN TOAN CHAY]" :
            (manualBarrierOpen ? "[DANG MO]" : "[DANG DONG]"),
            (unsigned)servoCurrentUs,
            servoActive ? "PWM-ON" : "NHA-PWM",
            webLinkLabel,
            camLinkOnline ? (camOccluded ? "FUSION (BI CHE - FAIL-SAFE)" : "FUSION") : "DOC LAP 24/7",
            edgeLabel);
        Serial.println("---------------------------------------------------------------");
    }
}

