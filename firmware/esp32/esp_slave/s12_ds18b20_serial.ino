// 12. QUET & IN ROM DS18B20 + LENH SERIAL MONITOR
bool isZeroRom(const uint8_t rom[8]) {
    for (int b = 0; b < 8; b++) {
        if (rom[b] != 0x00) return false;
    }
    return true;
}

bool romEquals(const uint8_t a[8], const uint8_t b[8]) {
    for (int i = 0; i < 8; i++) {
        if (a[i] != b[i]) return false;
    }
    return true;
}

void printMappedDs18b20Roms() {
    Serial.println("[DS18B20] Bang anh xa ROM hien tai (copy vao SLOT_ROM_OVERRIDE neu can khoa o):");
    for (int i = 0; i < 4; i++) {
        if (sensorMapped[i]) {
            const DeviceAddress& a = slotAddresses[i];
            Serial.printf("  %s -> {0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X, 0x%02X}\n",
                SLOT_IDS[i], a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]);
        } else {
            Serial.printf("  %s -> (CHUA PHAT HIEN CAM BIEN)\n", SLOT_IDS[i]);
        }
    }
}

void handleSerialInput() {
    if (Serial.available() > 0) {
        String input = Serial.readStringUntil('\n');
        input.trim();
        if (input.length() == 0) return;

        String upIn = input;
        upIn.toUpperCase();
        if (upIn == "TCAL" || upIn.startsWith("TCAL ")) {
            handleTempCalCommand(input);
            return;
        }
        if (upIn == "CAL" || upIn.startsWith("CAL ")) {
            handleUltraCalCommand(input);
            return;
        }
        if (input.equalsIgnoreCase("TN2 ON")) {
            logTn2 = true;
            Serial.println("TN2,t_ms,slot,ping1_cm,ping2_cm,ping3_cm,pre_cm,kalman_cm,out_cm,status");
        } else if (input.equalsIgnoreCase("TN2 OFF")) {
            logTn2 = false;
            Serial.println("TN2 OFF");
        } else if (input.equalsIgnoreCase("O")) {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang co chay! Barie bi KHOA CUONG BUC!");
            } else {
                manualBarrierOpen = true;
                servoManualPulseOverride = false;
                applyOutputs();
                publishStatusNow();
                Serial.printf("\n>> [THU CONG][P4]: Da MO Barie (%u us, xoay mem + tu nha PWM).\n", (unsigned)SERVO_OPEN_US);
            }
        } else if (input.equalsIgnoreCase("C")) {
            if (isEmergency) {
                Serial.println("\n[TU CHOI NGUY HIEM][P0]: DANG CO CHAY! KHONG DUOC PHEP DONG BARIE!");
            } else {
                manualBarrierOpen = false;
                servoManualPulseOverride = false;
                applyOutputs();
                publishStatusNow();
                Serial.printf("\n>> [THU CONG][P4]: Da DONG Barie (%u us, xoay mem + tu nha PWM).\n", (unsigned)SERVO_CLOSED_US);
            }
        } else if (input.equalsIgnoreCase("ROM")) {
            printMappedDs18b20Roms();
        } else if (input.equalsIgnoreCase("DIAG")) {
            Serial.println("\n================ [DIAG 4x4 TRIG x ECHO + MQ-2 ] ================");
            for (int e = 0; e < 4; e++) {
                uint8_t ep = PIN_ECHO[e];
                pinMode(ep, INPUT);
                delayMicroseconds(50);
                int idle = digitalRead(ep);
                if (ep >= 34) {
                    Serial.printf("  ECHO[%d] D%u: idle=%d | [INPUT-ONLY, KHONG CO PULLUP NOI]%s\n",
                                  e + 1, ep, idle,
                                  (idle == 1) ? " [TREO CAO!]" : " [OK]");
                } else {
                    pinMode(ep, INPUT_PULLUP);
                    delayMicroseconds(80);
                    int pu = digitalRead(ep);
                    pinMode(ep, INPUT);
                    Serial.printf("  ECHO[%d] D%u: idle=%d | pullup=%d %s\n",
                                  e + 1, ep, idle, pu,
                                  (idle == 1) ? "[KHOI TAO CAO / TREO!]" :
                                  (pu == 0 ? "[CO TRO KEO GND OK]" : "[HO DAY / MAT GND CHIA AP!]"));
                }
            }
            for (int t = 0; t < 4; t++) {
                uint8_t tp = PIN_TRIG[t];
                Serial.printf("  TRIG D%u ->", tp);
                for (int e = 0; e < 4; e++) {
                    uint8_t ep = PIN_ECHO[e];
                    digitalWrite(tp, LOW);
                    delayMicroseconds(4);
                    digitalWrite(tp, HIGH);
                    delayMicroseconds(12);
                    digitalWrite(tp, LOW);
                    unsigned long dur = pulseIn(ep, HIGH, 20000UL);
                    if (dur > 0) {
                        Serial.printf("  D%u=%.1fcm", ep, (dur * 0.0343f) * 0.5f);
                    } else {
                        Serial.printf("  D%u=--", ep);
                    }
                    delay(20);
                }
                Serial.println();
            }
            int gMin = 4095, gMax = 0, gSum = 0;
            for (int k = 0; k < 12; k++) {
                int v = analogRead(PIN_GAS_AOUT);
                if (v < gMin) gMin = v;
                if (v > gMax) gMax = v;
                gSum += v;
                delay(5);
            }
            Serial.printf("  MQ-2 D%u raw: min=%d avg=%d max=%d (mV~%d)\n",
                          PIN_GAS_AOUT, gMin, gSum / 12, gMax, (int)((gSum / 12.0f) * 3300.0f / 4095.0f));
            Serial.println("================================================================\n");
        } else if (input.equalsIgnoreCase("RELAY_TEST") || input.equalsIgnoreCase("R")) {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang co chay! Khong duoc kich hoat Relay!");
            } else {
                relayTestUntilMs = millis() + 5000UL;
                applyOutputs();
                publishStatusNow();
                Serial.printf("\n>> [TEST RELAY D%d]: DA KICH HOAT RELAY (HIGH -> DONG COM-NO) trong 5 giay! (Kiem tra tieng tach & den LED sac)\n", PIN_MASTER_RELAY);
            }
        } else if (input.equalsIgnoreCase("RELAY_OFF") || input.equalsIgnoreCase("RELAY OFF")) {
            relayTestUntilMs = 0;
            manualRelayMode = 0;
            applyOutputs();
            publishStatusNow();
            Serial.printf("\n>> [RELAY D%d]: TAT tay (ngat COM-NO, giu PWM tung o). Go RELAY_AUTO de tro ve tu dong.\n", PIN_MASTER_RELAY);
        } else if (input.equalsIgnoreCase("RELAY_ON") || input.equalsIgnoreCase("RELAY ON")) {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang ngat khan! Khong duoc bat Relay!");
            } else {
                relayTestUntilMs = 0;
                manualRelayMode = 1;
                applyOutputs();
                publishStatusNow();
                Serial.printf("\n>> [RELAY D%d]: BAT tay (dong COM-NO). Go RELAY_AUTO de tro ve tu dong.\n", PIN_MASTER_RELAY);
            }
        } else if (input.equalsIgnoreCase("RELAY_AUTO") || input.equalsIgnoreCase("RELAY AUTO")) {
            relayTestUntilMs = 0;
            manualRelayMode = -1;
            applyOutputs();
            publishStatusNow();
            Serial.printf("\n>> [RELAY D%d]: Tro ve TU DONG.\n", PIN_MASTER_RELAY);
        } else if (upIn == "XTALK") {
            for (int i = 0; i < 4; i++)
                Serial.printf(">> [NHIEU CHEO][%s] ty le %.0f%% | tong %lu xung | nguon gan nhat %s | %s\n", SLOT_IDS[i],
                              ultraXtalkRate[i] * 100.0f, (unsigned long)ultraXtalkHits[i],
                              ultraXtalkFrom[i] >= 0 ? SLOT_IDS[ultraXtalkFrom[i]] : "-", ultraXtalkFault[i] ? "LOI" : "OK");
        } else if (upIn == "MSGSIZE") {
            Serial.printf(">> [BAN TIN] UDP (Camera/Hub): %u byte (nguong %u, WiFiUDP 1460, lon hon -> lwIP chia manh) | MQTT (Web): %u byte (bo dem %u)\n",
                          (unsigned)buildStatusJson(true).length(), UDP_STATUS_MAX_BYTES,
                          (unsigned)buildStatusJson(false).length(), MQTT_BUFFER_BYTES);
        } else if (upIn.startsWith("UDPPAD")) {
            udpDebugPadBytes = (uint16_t)constrain(input.substring(6).toInt(), 0, 3000);
            Serial.printf(">> [UDP] Them %u byte dem vao ban tin UDP (0 = tat). Ban tin hien tai: %u byte.\n",
                          (unsigned)udpDebugPadBytes, (unsigned)buildStatusJson(true).length());
        } else if (input.equalsIgnoreCase("TRIGSCAN")) {
            // Do chan day HC-SR04: ban xung TRIG lan luot tren cac chan nghi ngo, nghe tieng vong tren moi chan co the la ECHO.
            // Tranh chan Relay/Servo/Coi/Quat/I2C/OneWire. LED PWM D19/D25 tam tach LEDC roi gan lai.
            if (isEmergency) { Serial.println("\n[CANH BAO][P0]: Dang ngat khan!"); return; }
            const uint8_t trigC[] = {26, 27, 5, 2, 25, 19, 18, 23};
            const uint8_t lisC[]  = {39, 34, 35, 36, 14, 26, 27, 5, 2, 25, 19};
            const int nT = sizeof(trigC), nL = sizeof(lisC);
            Serial.println("\n================ [TRIGSCAN: ban TRIG tung chan -> nghe ECHO moi chan (3 lan)] ================");
            for (int i = 0; i < 4; i++) {
                #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                    ledcDetach(PIN_CHARGER[i]);
                #else
                    ledcDetachPin(PIN_CHARGER[i]);
                #endif
            }
            for (int t = 0; t < nT; t++) {
                const uint8_t tp = trigC[t];
                String hits = "";
                int hitCnt[16] = {0}; unsigned long durSum[16] = {0};
                for (int rep = 0; rep < 3; rep++) {
                    for (int l = 0; l < nL; l++) {
                        if (lisC[l] == tp) continue;
                        pinMode(lisC[l], lisC[l] >= 34 ? INPUT : INPUT_PULLDOWN);
                    }
                    pinMode(tp, OUTPUT); digitalWrite(tp, LOW); delay(30);
                    int idle[16];
                    for (int l = 0; l < nL; l++) idle[l] = (lisC[l] == tp) ? 1 : (int)readGpioFast(lisC[l]);
                    unsigned long rise[16] = {0}; bool risen[16] = {false}, done[16] = {false};
                    digitalWrite(tp, HIGH); delayMicroseconds(12); digitalWrite(tp, LOW);
                    const unsigned long t0 = micros();
                    while (micros() - t0 < 30000UL) {
                        const unsigned long now = micros() - t0;
                        for (int l = 0; l < nL; l++) {
                            if (idle[l] || done[l]) continue;
                            const uint32_t v = readGpioFast(lisC[l]);
                            if (!risen[l] && v) { risen[l] = true; rise[l] = now; }
                            else if (risen[l] && !v) {
                                done[l] = true;
                                const unsigned long d = now - rise[l];
                                if (d >= 100 && d <= 25000) { hitCnt[l]++; durSum[l] += d; }
                            }
                        }
                    }
                    delay(40);
                }
                for (int l = 0; l < nL; l++) {
                    if (hitCnt[l] > 0) {
                        if (hits.length()) hits += " | ";
                        hits += String("D") + lisC[l] + "=" + String((durSum[l] / hitCnt[l]) * 0.0343f / 2.0f, 1) + "cm(" + hitCnt[l] + "/3)";
                    }
                }
                Serial.printf("  TRIG D%-2u -> %s\n", tp, hits.length() ? hits.c_str() : "(khong co tieng vong)");
            }
            // Tra lai cau hinh chan nhu luc chay binh thuong
            for (int i = 0; i < 4; i++) {
                digitalWrite(PIN_TRIG[i], LOW); pinMode(PIN_TRIG[i], OUTPUT);
                pinMode(PIN_ECHO[i], (PIN_ECHO[i] >= 34) ? INPUT : INPUT_PULLDOWN);
                reattachChargerPwm(i);
            }
            pinMode(2, INPUT_PULLDOWN);
            pinMode(5, INPUT_PULLUP);
            pinMode(PIN_GAS_AOUT, INPUT);
            attachUltrasonicEchoInterrupts();
            applyOutputs();
            Serial.println("  Doc: TRIG Dx -> Dy=..cm nghia la day TRIG cua mot cam bien dang o Dx va day ECHO cua no o Dy.");
            Serial.println("=========================================================================================\n");
        } else if (input.equalsIgnoreCase("PSCAN")) {
            // Do chi tiet xung moi: moi chan x (relay DONG/NGAT) x (tha noi sau 50us/500us/2ms/6ms/20ms + PULLDOWN + PULLUP) -> so lan HIGH / 20
            if (isEmergency) { Serial.println("\n[CANH BAO][P0]: Dang ngat khan!"); return; }
            const uint32_t waits[5] = {50, 500, 2000, 6000, 20000};
            Serial.println("\n================ [PSCAN XUNG MOI CHI TIET: so lan HIGH / 20] ================");
            for (int i = 0; i < 4; i++) {
                #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                    ledcDetach(PIN_CHARGER[i]);
                #else
                    ledcDetachPin(PIN_CHARGER[i]);
                #endif
            }
            for (int rs = 0; rs < 2; rs++) {
                digitalWrite(PIN_MASTER_RELAY, rs == 0 ? RELAY_CLOSED : RELAY_TRIPPED);
                delay(rs == 0 ? 150 : 400);
                for (int i = 0; i < 4; i++) {
                    const uint8_t p = PIN_CHARGER[i];
                    int cnt[7] = {0, 0, 0, 0, 0, 0, 0};
                    for (int w = 0; w < 5; w++) {
                        for (int k = 0; k < 20; k++) {
                            pinMode(p, OUTPUT); digitalWrite(p, LOW); delay(2);
                            pinMode(p, INPUT); delayMicroseconds(waits[w]);
                            cnt[w] += digitalRead(p);
                        }
                    }
                    for (int k = 0; k < 20; k++) { pinMode(p, INPUT_PULLDOWN); delay(3); cnt[5] += digitalRead(p); }
                    for (int k = 0; k < 20; k++) { pinMode(p, OUTPUT); digitalWrite(p, LOW); delay(2); pinMode(p, INPUT_PULLUP); delayMicroseconds(500); cnt[6] += digitalRead(p); }
                    Serial.printf("  PSCAN %s D%u Relay=%s | float 50us=%d 500us=%d 2ms=%d 6ms=%d 20ms=%d | PD=%d | PU500us=%d\n",
                                  SLOT_IDS[i], p, rs == 0 ? "DONG" : "NGAT", cnt[0], cnt[1], cnt[2], cnt[3], cnt[4], cnt[5], cnt[6]);
                }
            }
            for (int i = 0; i < 4; i++) reattachChargerPwm(i);
            applyOutputs();
            Serial.println("=========================================================================\n");
        } else if (input.equalsIgnoreCase("PDIAG")) {
            Serial.printf("\n================ [PDIAG 4 KENH PWM LED SAC | Relay D%u=%s] ================\n",
                          PIN_MASTER_RELAY, relayCurrentlyClosed ? "DONG" : "NGAT");
            for (int i = 0; i < 4; i++) {
                const uint8_t pin = PIN_CHARGER[i];
                uint32_t curDuty = 0;
                if (chargerPwmReady[i]) {
                    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                        curDuty = ledcRead(pin);
                    #else
                        curDuty = ledcRead(CHARGER_LEDC_CHANNELS[i]);
                    #endif
                }
                Serial.printf("  %s (D%u, ch=%u): ready=%d ledcDuty=%lu pct=%d manual=%d breath=%d\n",
                              SLOT_IDS[i], pin, CHARGER_LEDC_CHANNELS[i],
                              chargerPwmReady[i] ? 1 : 0, (unsigned long)curDuty,
                              chargingPower[i], manualChargerPwm[i], chargerBreathMode[i] ? 1 : 0);
            }
            if (!isEmergency) {
                for (int i = 0; i < 4; i++) {
                    const uint8_t pin = PIN_CHARGER[i];
                    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                        ledcDetach(pin);
                    #else
                        ledcDetachPin(pin);
                    #endif
                }
                digitalWrite(PIN_MASTER_RELAY, RELAY_CLOSED);
                delay(PDIAG_RELAY_ON_SETTLE_MS);
                int8_t onR[4], offR[4];
                for (int i = 0; i < 4; i++) onR[i] = probePinRaw(PIN_CHARGER[i]);
                digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED);
                delay(PDIAG_RELAY_OFF_SETTLE_MS);
                for (int i = 0; i < 4; i++) offR[i] = probePinRaw(PIN_CHARGER[i]);
                auto nm = [](int8_t r) { return r == 1 ? "KIN" : r == 0 ? "HO" : "CHUA-CHAC"; };
                for (int i = 0; i < 4; i++) {
                    const char* verdict =
                        (onR[i] == 1 && offR[i] == 1) ? "[LOI: relay NGAT van KIN -> chan bi keo len ngoai relay, kiem tra day]" :
                        (onR[i] == 1)  ? "[MACH KIN - sung dang cam]" :
                        (onR[i] == 0)  ? "[HO MACH - sung rut / gat TAT / dut day]" :
                                         "[CHUA CHAC - do lai]";
                    Serial.printf("  PROBE %s (D%u): RelayDONG=%s RelayNGAT=%s -> %s\n",
                                  SLOT_IDS[i], PIN_CHARGER[i], nm(onR[i]), nm(offR[i]), verdict);
                }
                for (int i = 0; i < 4; i++) reattachChargerPwm(i);
                applyOutputs();
            }
            Serial.println("=========================================================================\n");
        } else if (input.equalsIgnoreCase("PINCHECK")) {
            Serial.println("\n================ [PINCHECK 6 CHAN VUA DOI: D35, D2, D16, D5, D25, D17] ================");
            // 1. D35 (ECHO A04 - doi tu D25): do dien ap mV bang ADC1_CH7 + do xung 45ms
            pinMode(35, INPUT);
            int mvSum = 0;
            for (int k = 0; k < 8; k++) { mvSum += analogReadMilliVolts(35); delay(2); }
            pinMode(35, INPUT);
            attachUltrasonicEchoInterrupts();
            delay(1);
            Serial.printf("  [1] D35 (ECHO A01): idle_mV=%d mV | idle_dig=%d\n", mvSum / 8, (int)readGpioFast(35));
            digitalWrite(23, LOW); delayMicroseconds(5);
            digitalWrite(23, HIGH); delayMicroseconds(12);
            digitalWrite(23, LOW);
            unsigned long tStart = micros();
            int sawRise35 = 0; unsigned long riseUs35 = 0, dur35 = 0;
            while ((micros() - tStart) < 45000UL) {
                uint32_t v = readGpioFast(35);
                if (!sawRise35 && v) { sawRise35 = 1; riseUs35 = micros() - tStart; }
                else if (sawRise35 && !v) { dur35 = (micros() - tStart) - riseUs35; break; }
            }
            Serial.printf("      TRIG D23 -> D35 (45ms): sawRise=%d riseDelay=%luus pulseDur=%luus (%.1fcm)\n",
                          sawRise35, riseUs35, dur35, (dur35 * 0.0343f) * 0.5f);
            delay(30);

            // 2. D2 (TRIG A01 - doi tu TX2/17): kiem tra keo len/xuong & kha nang xuat LOW/HIGH
            pinMode(2, INPUT); delay(1); int d2_in = digitalRead(2);
            pinMode(2, INPUT_PULLDOWN); delay(1); int d2_pd = digitalRead(2);
            pinMode(2, INPUT_PULLUP); delay(1); int d2_pu = digitalRead(2);
            pinMode(2, OUTPUT);
            digitalWrite(2, LOW); delayMicroseconds(20); int d2_lo = digitalRead(2);
            digitalWrite(2, HIGH); delayMicroseconds(20); int d2_hi = digitalRead(2);
            digitalWrite(2, LOW);
            Serial.printf("  [2] D2  (TRIG A04): in=%d pd=%d pu=%d | driveLOW_rb=%d driveHIGH_rb=%d\n",
                          d2_in, d2_pd, d2_pu, d2_lo, d2_hi);
            // Do xuyen cheo D2 -> D14 (45ms) va quet thu cac chan cu/lan can (D17, D16, D25, D5, D12) xem day TRIG A04 co con nam do khong
            for (int i = 0; i < 4; i++) {
                #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                    ledcDetach(PIN_CHARGER[i]);
                #else
                    ledcDetachPin(PIN_CHARGER[i]);
                #endif
            }
            const uint8_t trigCands[] = {2, 17, 16, 25, 5, 12, 23, 19, 18};
            for (size_t c = 0; c < sizeof(trigCands); c++) {
                uint8_t tp = trigCands[c];
                pinMode(tp, OUTPUT);
                digitalWrite(tp, LOW); delayMicroseconds(5);
                digitalWrite(tp, HIGH); delayMicroseconds(12);
                digitalWrite(tp, LOW);
                unsigned long ts = micros();
                int r14 = 0, r35 = 0; unsigned long du14 = 0, du35 = 0, rs14 = 0, rs35 = 0;
                while ((micros() - ts) < 42000UL) {
                    uint32_t v14 = readGpioFast(14), v35 = readGpioFast(35);
                    unsigned long el = micros() - ts;
                    if (!r14 && v14) { r14 = 1; rs14 = el; } else if (r14 && !v14 && !du14) du14 = el - rs14;
                    if (!r35 && v35) { r35 = 1; rs35 = el; } else if (r35 && !v35 && !du35) du35 = el - rs35;
                    if ((!r14 && !r35 && el > 5000UL) || (r14 && du14 && r35 && du35)) break;
                }
                if (tp == 2 || tp == 17 || r14 || r35) {
                    Serial.printf("      SCAN TRIG D%-2u -> D14(rise=%d,dur=%luus) | D35(rise=%d,dur=%luus)\n",
                                  tp, r14, du14, r35, du35);
                }
                if (tp == 12) pinMode(12, INPUT_PULLDOWN);
                delay(25);
            }
            // Thu xem D25 (chan ECHO A01 cu) con day HC-SR04 nao khong khi ban D23
            pinMode(25, INPUT);
            digitalWrite(23, LOW); delayMicroseconds(5);
            digitalWrite(23, HIGH); delayMicroseconds(12);
            digitalWrite(23, LOW);
            unsigned long d25dur = pulseIn(25, HIGH, 42000UL);
            Serial.printf("      OLD-CHECK TRIG D23 -> D25(cu): pulseDur=%luus\n", d25dur);
            delay(20);

            // 3. Kiem tra 4 chan PWM moi (D16, D5, D25, D17): drive LOW/HIGH + 5 lan probe Relay ON/OFF (80ms settle)
            if (!isEmergency) {
                for (int i = 0; i < 4; i++) {
                    uint8_t p = PIN_CHARGER[i];
                    pinMode(p, OUTPUT);
                    digitalWrite(p, LOW); delayMicroseconds(30); int rbLo = digitalRead(p);
                    digitalWrite(p, HIGH); delayMicroseconds(30); int rbHi = digitalRead(p);
                    int onHiCnt = 0, onPdCnt = 0, offHiCnt = 0, puCnt = 0;
                    for (int r = 0; r < 5; r++) {
                        digitalWrite(PIN_MASTER_RELAY, RELAY_CLOSED); delay(60);
                        pinMode(p, OUTPUT); digitalWrite(p, LOW); delayMicroseconds(150);
                        pinMode(p, INPUT); delay(5); onHiCnt += digitalRead(p);
                        pinMode(p, INPUT_PULLDOWN); delay(2); onPdCnt += digitalRead(p);
                        digitalWrite(PIN_MASTER_RELAY, RELAY_TRIPPED); delay(60);
                        pinMode(p, OUTPUT); digitalWrite(p, LOW); delayMicroseconds(150);
                        pinMode(p, INPUT); delay(5); offHiCnt += digitalRead(p);
                        pinMode(p, INPUT_PULLUP); delay(2); puCnt += digitalRead(p);
                    }
                    Serial.printf("  [%d] %s (D%-2u): drvLo=%d drvHi=%d | RelayON_fl=%d/5 ON_pd=%d/5 | RelayOFF_fl=%d/5 OFF_pu=%d/5\n",
                                  i + 3, SLOT_IDS[i], p, rbLo, rbHi, onHiCnt, onPdCnt, offHiCnt, puCnt);
                }
            }
            for (int i = 0; i < 4; i++) {
                uint8_t p = PIN_CHARGER[i];
                digitalWrite(p, CHARGER_PWM_ACTIVE_LOW ? HIGH : LOW);
                pinMode(p, OUTPUT);
                #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
                    chargerPwmReady[i] = ledcAttachChannel(p, CHARGER_PWM_FREQ_HZ, 8, CHARGER_LEDC_CHANNELS[i]);
                #else
                    ledcAttachPin(p, CHARGER_LEDC_CHANNELS[i]);
                    chargerPwmReady[i] = true;
                #endif
            }
            pinMode(2, OUTPUT); digitalWrite(2, LOW);
            applyOutputs();
            Serial.println("=======================================================================================\n");
        } else if (input.equalsIgnoreCase("PAUTO") || input.equalsIgnoreCase("POFF")) {
            for (int i = 0; i < 4; i++) {
                manualChargerPwm[i] = -1;
                chargerBreathMode[i] = false;
            }
            applyOutputs();
            publishStatusNow();
            Serial.println("\n>> [PWM SAC]: Da tat test thu cong ca 4 o -> tro ve tu dong.");
        } else if (input.length() >= 2 && (input.charAt(0) == 'P' || input.charAt(0) == 'p') && input.charAt(1) >= '1' && input.charAt(1) <= '4') {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang co chay! Khong duoc test PWM sac!");
            } else {
                const uint8_t idx = (uint8_t)(input.charAt(1) - '1');
                String arg = input.substring(2);
                arg.trim();
                if (arg.startsWith("=")) { arg = arg.substring(1); arg.trim(); }
                if (arg.equalsIgnoreCase("AUTO") || arg.equalsIgnoreCase("OFF") || arg.length() == 0) {
                    manualChargerPwm[idx] = -1;
                    chargerBreathMode[idx] = false;
                    applyOutputs();
                    publishStatusNow();
                    Serial.printf("\n>> [PWM SAC %s D%u]: Tra ve che do tu dong (hien tai=%d%%).\n",
                                  SLOT_IDS[idx], PIN_CHARGER[idx], chargingPower[idx]);
                } else if (arg.equalsIgnoreCase("BREATH") || arg.equalsIgnoreCase("FADE") || arg.equalsIgnoreCase("PULSE")) {
                    manualChargerPwm[idx] = 50;
                    chargerBreathMode[idx] = true;
                    applyOutputs();
                    serviceChargerBreathing(true);
                    publishStatusNow();
                    Serial.printf("\n>> [PWM SAC %s D%u]: Bat che do LEN/XUONG lien tuc (chu ky 2.4s, %s) | Relay D%u=%s\n",
                                  SLOT_IDS[idx], PIN_CHARGER[idx],
                                  CHARGER_PWM_ACTIVE_LOW ? "Active-LOW" : "Active-HIGH",
                                  PIN_MASTER_RELAY, relayCurrentlyClosed ? "DONG" : "NGAT");
                } else {
                    const int pct = constrain(arg.toInt(), 0, 100);
                    chargerBreathMode[idx] = false;
                    manualChargerPwm[idx] = pct;
                    applyOutputs();
                    publishStatusNow();
                    const int raw = (pct * 255 + 50) / 100;
                    const int duty = CHARGER_PWM_ACTIVE_LOW ? (255 - raw) : raw;
                    Serial.printf("\n>> [PWM SAC %s D%u]: Dat PWM = %d%% (LEDC duty=%d/255 %s) | Relay D%u=%s\n",
                                  SLOT_IDS[idx], PIN_CHARGER[idx], pct, duty,
                                  CHARGER_PWM_ACTIVE_LOW ? "Active-LOW" : "Active-HIGH",
                                  PIN_MASTER_RELAY, relayCurrentlyClosed ? "DONG" : "NGAT");
                }
            }
        } else if (input.equalsIgnoreCase("FAUTO")) {
            manualFanLevel = -1;
            manualFanOverrideP3 = false;
            applyOutputs();
            publishStatusNow();
            Serial.printf("\n>> [TEST QUAT D%d]: Tra ve tu dong (effective=%d%%).\n",
                          PIN_FAN_PWM, effectiveFanPct);
        } else if (input.length() >= 2 && (input.charAt(0) == 'F' || input.charAt(0) == 'f') && isDigit(input.charAt(1))) {
            const bool forceP3 = input.endsWith("!");
            String numStr = forceP3 ? input.substring(1, input.length() - 1) : input.substring(1);
            int fp = constrain(numStr.toInt(), 0, 100);
            manualFanLevel = fp;
            manualFanOverrideP3 = forceP3;
            applyOutputs();
            publishStatusNow();
            Serial.printf("\n>> [TEST QUAT D%d]: Dat muc PWM = %d%%%s (effective=%d%%).\n",
                          PIN_FAN_PWM, fp, forceP3 ? " [BO QUA SAN P3]" : "", effectiveFanPct);
        #if ENABLE_ESPNOW_DISPLAY
        } else if (input.equalsIgnoreCase("NOW") || input.equalsIgnoreCase("ESPNOW")) {
            Serial.printf("[ESP-NOW] ESP32 MAC=%s | CH=%d | Paired=%s (%02X:%02X:%02X:%02X:%02X:%02X)\n",
                          WiFi.macAddress().c_str(), (int)WiFi.channel(),
                          espNowPeerPaired ? "YES" : "NO",
                          espNowPeerMac[0], espNowPeerMac[1], espNowPeerMac[2],
                          espNowPeerMac[3], espNowPeerMac[4], espNowPeerMac[5]);
            sendEspNowDisplayStatus(true);
        #endif
        #if ENABLE_OLED_SH1106
        } else if (input.equalsIgnoreCase("I2C")) {
            diagnoseOledI2cBus();
        } else if (input.equalsIgnoreCase("SSD1306")) {
            oledUseSh1106 = false;
            if (initOledDisplay()) renderOledStatus();
        } else if (input.equalsIgnoreCase("SH1106")) {
            oledUseSh1106 = true;
            if (initOledDisplay()) renderOledStatus();
        } else if (input.equalsIgnoreCase("FLIP")) {
            oledFlipped180 = !oledFlipped180;
            oledMirrorH = false;
            if (oledReady && activeOled) {
                activeOled->setDisplayRotation(oledFlipped180 ? U8G2_R2 : U8G2_R0);
                renderOledStatus();
            }
            Serial.printf("[OLED] Da xoay man hinh: %s do\n", oledFlipped180 ? "180" : "0");
        } else if (input.equalsIgnoreCase("MIRROR")) {
            oledMirrorH = !oledMirrorH;
            oledFlipped180 = false;
            if (oledReady && activeOled) {
                activeOled->setDisplayRotation(oledMirrorH ? U8G2_MIRROR : U8G2_R0);
                renderOledStatus();
            }
            Serial.printf("[OLED] Che do guong ngang (U8G2_MIRROR): %s\n", oledMirrorH ? "BAT" : "TAT");
        } else if (input.equalsIgnoreCase("REVBOX")) {
            oledReverseSlots = !oledReverseSlots;
            if (oledReady && activeOled) renderOledStatus();
            Serial.printf("[OLED] Dao vi tri 4 khung A1..A4: %s\n", oledReverseSlots ? "A4->A1" : "A1->A4");
        } else if (input.length() == 1 && (input.charAt(0) == 'a' || input.charAt(0) == 'b' || input.charAt(0) == 'd' || input.charAt(0) == 'e')) {
            runOledDiagnosticProfile(input.charAt(0));
            if (input.charAt(0) == 'e') renderOledStatus();
        #endif
        } else if (input.length() == 1 && input.charAt(0) >= '1' && input.charAt(0) <= '3') {
            if (isEmergency) {
                Serial.println("\n[CANH BAO][P0]: Dang co chay! Khong duoc test servo!");
            } else {
                const uint8_t idx = (uint8_t)(input.charAt(0) - '1');
                const uint16_t targetUs = SERVO_PRESET_US[idx];
                servoManualPulseOverride = (idx == 0);
                if (idx == 1) manualBarrierOpen = false;
                if (idx == 2) manualBarrierOpen = true;
                commandBarrierServoUs(targetUs, true);
                Serial.printf("\n>> [TEST SERVO][P4]: Preset %c -> %u us (1=950 giua, 2=1200 dong, 3=680 mo)\n",
                              input.charAt(0), (unsigned)targetUs);
            }
        } else if (isDigit(input.charAt(0))) {
            int val = input.toInt();
            if (!isEmergency) {
                if (val >= SERVO_MIN_SAFE_US && val <= SERVO_MAX_SAFE_US) {
                    servoManualPulseOverride = true;
                    commandBarrierServoUs((uint16_t)val, true);
                    Serial.printf("\n>> [TEST SERVO][P4]: Xoay mem den xung truc tiep %d us!\n", val);
                } else if (val >= 0 && val <= 180) {
                    // Quy doi an toan 0..90 -> 680..1200 us (chan vuot nguong nhua SG90!)
                    const int clampedDeg = constrain(val, 0, 90);
                    const uint16_t mappedUs = (uint16_t)map(clampedDeg, 0, 90, SERVO_OPEN_US, SERVO_CLOSED_US);
                    servoManualPulseOverride = true;
                    commandBarrierServoUs(mappedUs, true);
                    Serial.printf("\n>> [TEST SERVO][P4]: %d do -> quy doi an toan %u us (680=MO .. 1200=DONG)!\n",
                                  clampedDeg, (unsigned)mappedUs);
                } else if (val > 180 && val < SERVO_MIN_SAFE_US) {
                    Serial.printf("\n[TEST SERVO][CANH BAO]: TU CHOI %d us < %u us — servo qua hanh trinh gay SUT AP 5V, OLED ESP32 se tat!\n",
                                  val, (unsigned)SERVO_MIN_SAFE_US);
                }
            }
        }
    }
}

void waitWhileServicing(uint32_t waitMs) {
    const uint32_t start = millis();
    while ((uint32_t)(millis() - start) < waitMs) {
        handleSerialInput();
        serviceBarrierServo();
        serviceFanKickstart();
        serviceChargerBreathing();
        #if ENABLE_LAN_EDGE_SYNC
            handleLanUdpPackets();
        #endif
        #if ENABLE_EMQX_MQTT
            if (mqtt.connected()) mqtt.loop();
        #endif
        delay(1);
    }
}

// MQ-2: doc 8 mau; do lech lon (day long / tiep xuc chap chon) -> danh dau loi cam bien khi
int  gasSpreadLast = 0;
int  readGasAdcAveraged() {
    int mn = 4095, mx = 0; long sum = 0;
    for (int k = 0; k < 8; k++) {
        const int v = analogRead(PIN_GAS_AOUT);
        sum += v; if (v < mn) mn = v; if (v > mx) mx = v;
        delayMicroseconds(150);
    }
    gasSpreadLast = mx - mn;
    return (int)(sum / 8L);
}

// Trung vi 5 lan doc gan nhat (luon la gia tri do that) + phat hien chap chon:
// 8 mau trong 1 lan doc lech > GAS_UNSTABLE_SPREAD lien tuc GAS_BAD_STREAK lan -> gasSensorOk = false (chi canh bao)
int  gasHist[5] = {-1, -1, -1, -1, -1};
uint8_t gasHistIdx = 0, gasBadStreak = 0, gasGoodStreak = 0;
int updateGasFiltered(int raw) {
    // MQ-2: nen sach ~0..80 ADC la BINH THUONG -> chi bao loi khi 8 mau dao dong > GAS_UNSTABLE_SPREAD (chap chon)
    const bool bad = (gasSpreadLast > GAS_UNSTABLE_SPREAD);
    if (bad) { if (gasBadStreak < 255) gasBadStreak++; gasGoodStreak = 0; }
    else     { if (gasGoodStreak < 255) gasGoodStreak++; gasBadStreak = 0; }
    if (gasSensorOk && gasBadStreak >= GAS_BAD_STREAK) {
        gasSensorOk = false;
        Serial.printf(">> [MQ-2 D%u] LOI CAM BIEN KHI: raw=%d lech=%d -> tiep xuc chap chon? Van dung trung vi 5 lan do that.\n",
                      PIN_GAS_AOUT, raw, gasSpreadLast);
    } else if (!gasSensorOk && gasGoodStreak >= GAS_GOOD_STREAK) {
        gasSensorOk = true;
        Serial.printf(">> [MQ-2 D%u] Cam bien khi on dinh tro lai (raw=%d).\n", PIN_GAS_AOUT, raw);
    }
    // Luon ghi gia tri DO THAT (truoc: bo qua lan doc "xau" -> giu cung gia tri cu, vd 1110 ADC = 30% khi khong khi sach).
    // Trung vi 5 lan du loc xung nhieu don le; quyet dinh P0 van can GAS_HOLD_MS lien tuc.
    gasHist[gasHistIdx] = raw; gasHistIdx = (gasHistIdx + 1) % 5;
    int v[5], n = 0;
    for (int k = 0; k < 5; k++) if (gasHist[k] >= 0) v[n++] = gasHist[k];
    if (n == 0) return raw;
    for (int a = 1; a < n; a++) { int x = v[a], b = a - 1; while (b >= 0 && v[b] > x) { v[b + 1] = v[b]; b--; } v[b + 1] = x; }
    return v[n / 2];
}

enum UltraReadStatus : uint8_t {
    ULTRA_OK_DIST      = 0,  // Do duoc khoang cach hop le (1.0 .. 200 cm, da loc 3 tang)
    ULTRA_OUT_OF_RANGE = 1,  // ECHO co len HIGH (cam bien SONG 100%) nhung ngoai tam do (>200cm / khoang trong) -> KHONG PHAI LOI!
    ULTRA_HW_FAULT     = 2   // LOI PHAN CUNG THAT: ECHO khong len HIGH sau TRIG (dut day / mat 5V) hoac ket HIGH truoc TRIG!
};

