// 8. BO PHAN XU UU TIEN P0 -> P5 & CO CAU CHAP HANH
void applyOutputs() {
    isEmergency = sensorEmergency || p0SafetyLatched || manualEmergency;
    evaluateSlotApprovals();
    serviceStopReasonTracking();

    faultedSlotCount = 0;
    String faultedList = "";
    String blindList = "";   // HC-SR04 loi + mat/che Camera -> khoa o
    int lockedSlotCount = 0;
    for (int i = 0; i < 4; i++) {
        if (slotTempFault[i]) {
            faultedSlotCount++;
            if (faultedList.length() > 0) faultedList += ",";
            faultedList += SLOT_IDS[i];
        }
        if (isSlotSensorBlind(i)) {
            if (blindList.length() > 0) blindList += ",";
            blindList += SLOT_IDS[i];
        }
        if (isSlotLocked(i)) lockedSlotCount++;
    }

    // TANG P0 (CAO NHAT): PCCC KHAN CAP CUC BO
    if (isEmergency) {
        currentFsmState = "TRIPPED";
        activePriorityLevel = "P0";
        if (tripSources != 0) {
            String why = "";
            if (tripSources & TRIP_MANUAL) why += "Ngat khan thu cong";
            if (tripSources & TRIP_CAMERA) why += String(why.length() ? " + " : "") + "Camera AI bao chay/khoi";
            if (tripSources & TRIP_HEAT)   why += String(why.length() ? " + " : "") + "Qua nhiet >=60C / tang nhiet nhanh";
            if (tripSources & TRIP_GAS)    why += String(why.length() ? " + " : "") + "Khi gas nguy hiem";
            activePriorityReason = "PCCC: " + why;
        } else if (gasValue >= GAS_FIRE_LIMIT) {
            activePriorityReason = String("PCCC: Khi gas vuot nguong (") + String(gasValue) + "/" + String(GAS_ADC_MAX) + " ADC)";
        } else if (sensorEmergency || p0SafetyLatched) {
            activePriorityReason = "PCCC: Qua nhiet >= 60C / RoR >= 0.5C/s hoac Khi gas nguy hiem (Da chot khoa)";
        } else if (camPcccAlarm) {
            activePriorityReason = "PCCC: Canh bao chay/khoi tu Camera AI";
        } else {
            activePriorityReason = "PCCC: Ngat khan cap thu cong tu Web SEPCS";
        }

        manualFanOverrideP3 = false;
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED); // Cat Relay tong D22
        for (int i = 0; i < 4; i++) {
            slotApprovedForCharge[i] = false;
            manualChargerPwm[i] = -1;
            chargerBreathMode[i] = false;
            setChargerPower(i, 0);
        }

        servoManualPulseOverride = false;
        commandBarrierServoUs(SERVO_OPEN_US);          // Khoa cuong buc MO thoat hiem (680 us an toan)
        writeFanPwm(100);                              // Quat 100% + 2 LED xanh duong sang het co
        setBuzzerOutput(true);                         // Coi D33 = LOW (keu)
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
            manualChargerPwm[i] = -1;
            chargerBreathMode[i] = false;
            setChargerPower(i, 0);
        }
        if (!servoManualPulseOverride) {
            commandBarrierServoUs(manualBarrierOpen ? SERVO_OPEN_US : SERVO_CLOSED_US);
        }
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
        if (!servoManualPulseOverride) {
            commandBarrierServoUs(manualBarrierOpen ? SERVO_OPEN_US : SERVO_CLOSED_US);
        }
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
    if (!servoManualPulseOverride) {
        commandBarrierServoUs(manualBarrierOpen ? SERVO_OPEN_US : SERVO_CLOSED_US);
    }
    writeFanPwm(computeEffectiveFanPct());

    String alignBlockedList = "";
    String occludedBlockedList = "";
    String waitingCamList = "";
    String confirming30sList = "";
    bool anySlotManualStop = false;
    bool anySlotCharging = false;
    bool anySlotFullHold = false;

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
            const uint32_t slotTargetSec = (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])
                ? (PARK_FAST_DUAL_CONFIRM_MS / 1000UL)
                : (PARK_CONFIRM_MS / 1000UL);
            if (confirming30sList.length() > 0) confirming30sList += ",";
            confirming30sList += String(SLOT_IDS[i]) + "(" + String(parkConfirmSec[i]) + "/" + String(slotTargetSec) + "s)";
        }

        const unsigned long socNow = millis();
        const bool cableStillPlugged = (!camLinkOnline || camOccluded || camCableConnected[i]);
        if (chargerBreathMode[i]) {
            anySlotCharging = true;
            chargingPower[i] = 50;
            slotLastSocTickMs[i] = socNow;
        } else if (manualChargerPwm[i] >= 0) {
            if (manualChargerPwm[i] > 0) anySlotCharging = true;
            setChargerPower(i, (uint8_t)manualChargerPwm[i]);
            slotLastSocTickMs[i] = socNow;
        } else if (isSlotGunPlugged(i) && !slotChargeFull[i]) {
            if (advanceSlotCharging(i, socNow)) {
                anySlotCharging = true;
            } else if (isOccupied[i] && slotChargeFull[i] && slotChargeAllowed[i] && !isSlotLocked(i) && cableStillPlugged) {
                anySlotFullHold = true;
            }
        } else {
            slotLastSocTickMs[i] = socNow;
            slotRampElapsedMs[i] = 0;
            slotDipHoldUntilMs[i] = 0;
            setChargerPower(i, 0);
            if (isOccupied[i] && slotChargeFull[i] && slotChargeAllowed[i] && !isSlotLocked(i) && cableStillPlugged) {
                anySlotFullHold = true;
            }
        }
    }

    // Giu dong Relay tong D22 khi co o dang sac HOAC da dat moc sac day
    // P0 PCCC / P1 STOPPED / 4/4 loi van return som o tren va ngat Relay D22 tuc thi 0ms.
    const bool relayTestActive = (relayTestUntilMs > 0 && (long)(relayTestUntilMs - millis()) > 0);
    if (relayTestUntilMs > 0 && !relayTestActive) {
        relayTestUntilMs = 0;
    }
    // Relay tong D22: DONG khi co >= 1 xe DO DUNG vi tri
    // Cap/cat sac tung o chi bang PWM -> relay khong nhay theo tung lan cap sac.
    bool anyCarParkedCorrectly = false;
    for (int i = 0; i < 4; i++) {
        if (isOccupied[i] && !isSlotAlignBlocked(i) && !isSlotLocked(i)) { anyCarParkedCorrectly = true; break; }   // O bi KHOA (loi nhiet / mu cam bien): khong dong relay
    }
    // Bat/Tat tay thong thuong (khong phai Dung khan cap): TAT = ngat D22 nhung GIU PWM tung o (de do ho mach nhanh LED)
    if (manualRelayMode == 0) {
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
    } else if (manualRelayMode == 1 || anyCarParkedCorrectly || anySlotCharging || anySlotFullHold || relayTestActive) {
        relayCurrentlyClosed = true;
        digitalWrite(PIN_MASTER_RELAY, RELAY_CLOSED);
    } else {
        relayCurrentlyClosed = false;
        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
    }

    if (lockedSlotCount >= 4) {
        activePriorityLevel = "P1";
        activePriorityReason = "Khoa 4/4 o (loi nhiet: " + (faultedList.length() ? faultedList : String("-")) +
                               " | sieu am + Camera loi: " + (blindList.length() ? blindList : String("-")) + ") - Chan xe vao bai";
    } else if (faultedSlotCount > 0 || blindList.length() > 0) {
        activePriorityLevel = "P1";
        activePriorityReason = "";
        if (faultedSlotCount > 0) activePriorityReason += "Loi cam bien nhiet tai " + faultedList;
        if (blindList.length() > 0) {
            if (activePriorityReason.length() > 0) activePriorityReason += " | ";
            activePriorityReason += "Sieu am + Camera cung loi tai " + blindList;
        }
        activePriorityReason += " (khoa rieng o loi)";
    } else if (alignBlockedList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Tu choi cap sac " + alignBlockedList + " do do lech/cheo";
    } else if (occludedBlockedList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = String(camLinkOnline ? "Camera AI bi che" : "Mat tin hieu Camera AI") +
                               " - Cho xung moi xac nhan cam sung tai " + occludedBlockedList + " (sac toi da 50%)";
    } else if (waitingCamList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Cho cam day sac tai " + waitingCamList;
    } else if (confirming30sList.length() > 0) {
        activePriorityLevel = "P2";
        activePriorityReason = "Dang xac nhan do xe: " + confirming30sList;
    } else if (warmOverheat || gasPct >= GAS_WARN_PCT) {
        activePriorityLevel = "P3";
        const int minFan = getSafetyMinFanPct();
        activePriorityReason = (minFan > 0)
            ? ((warmOverheat ? String("Canh bao nhiet do cao (") + String(safetyMaxTempC, 1) + "C)"
                             : String("Canh bao khi gas (") + String(gasPct) + "%)")
               + ": Quat D4 -> " + String(minFan) + "%")
            : "Canh bao nhiet/khi gas";
    } else if (manualBarrierOpen || manualBuzzerOn || manualFanLevel >= 0 || anySlotManualStop) {
        activePriorityLevel = "P4";
        activePriorityReason = "Dang chay lenh dieu khien thu cong (Web SEPCS / Serial)";
    } else {
        activePriorityLevel = "P5";
        activePriorityReason = anyCarParked
            ? (String("Van hanh binh thuong (Den sac PWM, Quat ") + String(effectiveFanPct) + "%)")
            : String("Standby Zero-Power (0/4 xe - Ngat Relay D22)");
    }
}

