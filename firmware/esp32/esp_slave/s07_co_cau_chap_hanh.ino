// 7. DIEU KHIEN CO CAU CHAP HANH MACH THAT
void setBuzzerOutput(bool on) {
    buzzerCurrentlyOn = on;
    digitalWrite(PIN_BUZZER, on ? BUZZER_ACTIVE_LEVEL : BUZZER_IDLE_LEVEL);
}

// Dieu khien Servo Barie D13 bang LEDC goc (50Hz 16-bit Kenh 0) + xoay mem 25us/18ms + tu nha PWM sau 450ms
bool outputBarrierServoPulse(uint16_t pulseUs) {
    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        if (!servoReady) {
            servoReady = ledcAttachChannel(PIN_SERVO_BARRIER, 50, 16, SERVO_LEDC_CHANNEL);
        }
        if (!servoReady) {
            Serial.println("[SERVO] LOI khoi tao LEDC PWM D13!");
            return false;
        }
        const uint32_t duty = (pulseUs == 0) ? 0UL : ((uint32_t)pulseUs * 65536UL / 20000UL);
        return ledcWrite(PIN_SERVO_BARRIER, duty);
    #else
        if (!servoReady) {
            ledcSetup(SERVO_LEDC_CHANNEL, 50, 16);
            ledcAttachPin(PIN_SERVO_BARRIER, SERVO_LEDC_CHANNEL);
            servoReady = true;
        }
        const uint32_t duty = (pulseUs == 0) ? 0UL : ((uint32_t)pulseUs * 65536UL / 20000UL);
        ledcWrite(SERVO_LEDC_CHANNEL, duty);
        return true;
    #endif
}

void commandBarrierServoUs(uint16_t pulseUs, bool forceReassert = false) {
    pulseUs = constrain(pulseUs, SERVO_MIN_SAFE_US, SERVO_MAX_SAFE_US);
    // Chi kich hoat lai PWM khi muc tieu thay doi (hoac ep re-assert), giu PWM = 0 khi dang dung yen de chong re/ket/nhieu OLED!
    if (servoInitialized && !forceReassert && pulseUs == servoTargetUs) {
        return;
    }
    const uint32_t now = millis();
    servoTargetUs = pulseUs;
    if (!servoInitialized) {
        servoCurrentUs = pulseUs;
        servoInitialized = true;
    }
    if (!outputBarrierServoPulse(servoCurrentUs)) return;
    servoActive = true;
    servoLastActiveMs = now;
    servoLastStepMs = now;
    servoReachedMs = (servoCurrentUs == servoTargetUs) ? now : 0;
    Serial.printf("[SERVO D13] Muc tieu: %u us (hien tai: %u us)\n", (unsigned)pulseUs, (unsigned)servoCurrentUs);
}

void serviceBarrierServo() {
    if (!servoActive || !servoReady) return;
    const uint32_t now = millis();
    servoLastActiveMs = now;
    if (servoCurrentUs != servoTargetUs) {
        if ((now - servoLastStepMs) < SERVO_STEP_INTERVAL_MS) return;
        servoLastStepMs = now;
        if (servoCurrentUs < servoTargetUs) {
            const uint16_t diff = servoTargetUs - servoCurrentUs;
            servoCurrentUs += (diff > SERVO_STEP_US) ? SERVO_STEP_US : diff;
        } else {
            const uint16_t diff = servoCurrentUs - servoTargetUs;
            servoCurrentUs -= (diff > SERVO_STEP_US) ? SERVO_STEP_US : diff;
        }
        outputBarrierServoPulse(servoCurrentUs);
        if (servoCurrentUs == servoTargetUs) {
            servoReachedMs = now;
        }
        return;
    }
    if (servoReachedMs == 0) {
        servoReachedMs = now;
        return;
    }
    if ((now - servoReachedMs) >= SERVO_SETTLE_MS) {
        // Tu dong nha xung PWM sau khi on dinh 450ms -> triet tieu re mo-to, sut ap 5V, ket cung SG90 & nhieu I2C OLED!
        outputBarrierServoPulse(0);
        servoActive = false;
        servoReachedMs = 0;
    }
}

static inline uint32_t IRAM_ATTR readGpioFast(uint8_t pin) {
    return (pin < 32)
        ? ((REG_READ(GPIO_IN_REG) >> pin) & 1U)
        : ((REG_READ(GPIO_IN1_REG) >> (pin - 32)) & 1U);
}

// 4 kenh PWM doc lap cho 4 LED tru sac A01..A04 (Active-LOW khi giu nguyen COM Relay = +3.3V).
void writeRawChargerDuty(uint8_t slot, int raw) {
    if (slot >= 4) return;
    raw = constrain(raw, 0, 255);
    const int duty = CHARGER_PWM_ACTIVE_LOW ? (255 - raw) : raw;
    if (chargerPwmReady[slot]) {
        #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
            ledcWrite(PIN_CHARGER[slot], duty);
        #else
            ledcWrite(CHARGER_LEDC_CHANNELS[slot], duty);
        #endif
    } else {
        const bool on = (raw > 0);
        digitalWrite(PIN_CHARGER[slot], (CHARGER_PWM_ACTIVE_LOW ? !on : on) ? HIGH : LOW);
    }
}

void setChargerPower(uint8_t slot, uint8_t powerPercent) {
    if (slot >= 4) return;
    const int pct = constrain((int)powerPercent, 0, 100);
    chargingPower[slot] = pct;
    const int raw = (pct * 255 + 50) / 100;
    writeRawChargerDuty(slot, raw);
}

void serviceChargerBreathing(bool force = false) {
    static unsigned long lastStepMs = 0;
    const unsigned long now = millis();
    if (!force && (unsigned long)(now - lastStepMs) < 20UL) return;
    lastStepMs = now;
    if (isEmergency || systemStopped || !relayCurrentlyClosed) return;
    bool any = false;
    for (int i = 0; i < 4; i++) {
        if (chargerBreathMode[i]) { any = true; break; }
    }
    if (!any) return;
    const unsigned long periodMs = 2400UL;
    const unsigned long halfMs = periodMs / 2UL;
    const unsigned long phase = now % periodMs;
    const float u = (phase < halfMs) ? ((float)phase / (float)halfMs)
                                     : ((float)(periodMs - phase) / (float)halfMs);
    const float g = u * u * u; // Gamma cong de mat nguoi thay ro tat han -> mo -> sang ruc -> tat han
    const int raw = constrain((int)(g * 255.0f + 0.5f), 0, 255);
    for (int i = 0; i < 4; i++) {
        if (chargerBreathMode[i]) writeRawChargerDuty(i, raw);
    }
}

void writeRawFanDuty(int duty) {
    duty = constrain(duty, 0, 255);
    #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcWrite(PIN_FAN_PWM, duty);
    #else
        ledcWrite(FAN_LEDC_CHANNEL, duty);
    #endif
}

void writeFanPwm(int pct) {
    pct = constrain(pct, 0, 100);
    const int prevPct = lastAppliedFanPct;
    effectiveFanPct   = pct;
    lastAppliedFanPct = pct;

    if (pct == 0) {
        fanKickActive = false;
        writeRawFanDuty(0);
        return;
    }

    // Kick-start 100% (khong block loop) moi khi quat khoi dong tu 0% len muc < 100% (ke ca muc Yeu 80%):
    // MOSFET IRF520 chi duoc kich 3.3V nen PWM 80% tu trang thai dung khong thang noi ma sat tinh.
    if (prevPct == 0 && pct < 100) {
        fanKickActive = true;
        fanKickEndMs  = millis() + FAN_KICKSTART_MS;
        writeRawFanDuty(255);
        return;
    }

    if (!fanKickActive || pct >= 100) {
        fanKickActive = false;
        writeRawFanDuty((pct * 255) / 100);
    }
}

void serviceFanKickstart() {
    if (fanKickActive && (long)(millis() - fanKickEndMs) >= 0) {
        fanKickActive = false;
        writeRawFanDuty((effectiveFanPct * 255) / 100);
    }
}

int getSafetyMinFanPct() {
    if (isEmergency || fanCooldownLatched) return FAN_PCT_HIGH;                         // Nguy hiem (P0) / dang ha nhiet sau su co -> Manh 100%
    const bool tHigh = safetyTempValid && safetyMaxTempC >= TEMP_HIGH_LIMIT;
    const bool tWarn = warmOverheat || (safetyTempValid && safetyMaxTempC >= TEMP_WARN_LIMIT);
    if (tHigh || gasPct >= GAS_HIGH_PCT) return FAN_PCT_HIGH;                          // >= 50C hoac gas >= 50% -> Manh 100%
    if (tWarn || gasPct >= GAS_WARN_PCT) return FAN_PCT_LOW;                           // >= 40C hoac gas >= 40% -> Yeu 80%
    return FAN_PCT_OFF;                                                                 // Mac dinh -> Tat 0%
}

int computeEffectiveFanPct() {
    if (isEmergency || fanCooldownLatched) return FAN_PCT_HIGH;
    const int target = (manualFanLevel >= 0) ? manualFanLevel : DEFAULT_FAN_PCT;
    if (manualFanOverrideP3 && manualFanLevel >= 0) return target;
    const int safetyMin = getSafetyMinFanPct();
    return max(safetyMin, target);
}

// Duong cong sac CC-CV: ramp mem 0%->100% (0->3.3V) trong 10s, giu dinh 100% toi 70% SoC, >70% giam dan ve moc targetSoc.
uint8_t computeChargeCurvePwm(float soc, unsigned long rampMs, uint8_t targetSoc, bool thermalDerate) {
    if (targetSoc != 80 && targetSoc != 90 && targetSoc != 100) targetSoc = 100;
    if (soc >= (float)targetSoc) return 0;
    const float rampFrac = constrain((float)rampMs / (float)CHARGE_RAMP_UP_MS, 0.0f, 1.0f);
    const float rampPct = 100.0f * rampFrac;
    float curvePct = 100.0f;
    if (soc > SOC_TAPER_START_PCT && (float)targetSoc > SOC_TAPER_START_PCT) {
        const float span = (float)targetSoc - SOC_TAPER_START_PCT;
        const float t = constrain((soc - SOC_TAPER_START_PCT) / span, 0.0f, 1.0f);
        curvePct = 100.0f - 85.0f * t;
    }
    int out = (int)roundf(constrain(min(rampPct, curvePct), 0.0f, 100.0f));
    if (thermalDerate && out > 50) out = 50;
    return (uint8_t)out;
}

// Du doan (giay) toi luc GIAM CONG SUAT va luc NGAT SAC
// Mo phong tung giay bang chinh computeChargeCurvePwm + toc do SoC
// taperSec = 0 neu cong suat dang giam san; 0xFFFF neu khong du doan duoc trong 1 gio.
void predictChargeEta(int i, bool derate, uint16_t& taperSec, uint16_t& fullSec, float& taperSoc) {
    const uint8_t cap = (slotTargetSoc[i] == 80 || slotTargetSoc[i] == 90) ? slotTargetSoc[i] : 100;
    float soc = slotSocPct[i];
    unsigned long ramp = slotRampElapsedMs[i];
    const uint8_t peak = derate ? 50 : 100;
    taperSec = 0xFFFF; fullSec = 0xFFFF; taperSoc = soc;
    for (uint16_t t = 0; t < 3600; t++) {
        if (soc >= (float)cap) {
            fullSec = t;
            if (taperSec == 0xFFFF) { taperSec = t; taperSoc = soc; }
            return;
        }
        const uint8_t pct = computeChargeCurvePwm(soc, ramp, cap, derate);
        if (taperSec == 0xFFFF && ramp >= CHARGE_RAMP_UP_MS && pct < peak) { taperSec = t; taperSoc = soc; }
        soc = min((float)cap, soc + (pct / 100.0f) * SOC_FULL_RATE_PCT_PER_S);
        ramp = min((unsigned long)CHARGE_RAMP_UP_MS, ramp + 1000UL);
    }
}

inline bool isSlotActivelyCharging(int i) {
    if (i < 0 || i >= 4) return false;
    return isOccupied[i] && (chargingPower[i] > 0 || (slotApprovedForCharge[i] && !slotChargeFull[i]));
}

inline uint8_t encodeTargetSocBits(uint8_t targetSoc) {
    if (targetSoc == 80) return 1;
    if (targetSoc == 90) return 2;
    return 0; // 100% mac dinh
}

// Cap nhat 1 buoc ramp PWM & SoC (dung chung trong applyOutputs va serviceChargingRamp 100ms). Tra ve true neu o dang sac.
// Muc pin khi cam NGAU NHIEN (mo phong nhieu tinh huong): 4 nhom co trong so, dung bo sinh so ngau nhien phan cung esp_random()
float randomStartSoc(int i) {
    struct Bucket { uint8_t weight, lo, hi; const char* name; };
    static const Bucket B[] = {
        // 22/12/2026 (demo): MOI xe vao bai deu co pin ngau nhien DUOI 40% (10-39%)
        {35, 10, 19, "PIN YEU"},      // tang cong suat dan, sac toi da lau
        {40, 20, 29, "~20%"},         // truong hop pho bien nhat khi demo
        {25, 30, 39, "~30%"},         // van duoi 40%
    };
    uint32_t r = esp_random() % 100U, acc = 0;
    const Bucket* b = &B[0];
    for (const Bucket& x : B) { acc += x.weight; if (r < acc) { b = &x; break; } }
    const float soc = (float)(b->lo + (esp_random() % (uint32_t)(b->hi - b->lo + 1)));
    Serial.printf(">> [PIN][%s] Xe moi cam: pin ngau nhien %.0f%% (nhom %s) | moc sac %u%%\n",
                  SLOT_IDS[i], soc, b->name, (unsigned)slotTargetSoc[i]);
    return soc;
}

bool advanceSlotCharging(int i, unsigned long now) {
    if (!slotChargeSessionInit[i]) {
        slotChargeSessionInit[i] = true;
        slotSocPct[i] = RANDOM_START_SOC ? randomStartSoc(i) : SOC_START_PCT;
        slotChargeFull[i] = false;
        slotRampElapsedMs[i] = 0;
        slotLastSocTickMs[i] = now;
    }
    const unsigned long dtMs = (slotLastSocTickMs[i] > 0 && now >= slotLastSocTickMs[i])
        ? min(5000UL, now - slotLastSocTickMs[i])
        : 0UL;
    slotLastSocTickMs[i] = now;
    const bool dipHolding = (slotDipHoldUntilMs[i] > 0) && ((long)(slotDipHoldUntilMs[i] - now) > 0);
    if (slotDipHoldUntilMs[i] > 0 && !dipHolding) {
        slotDipHoldUntilMs[i] = 0;
        Serial.printf(">> [SAC][%s] Het giu ha ap -> tang dan lai nhu ramp binh thuong (~10%%/s).\n", SLOT_IDS[i]);
    }
    if (!dipHolding && slotRampElapsedMs[i] < CHARGE_RAMP_UP_MS) {
        slotRampElapsedMs[i] = min((unsigned long)CHARGE_RAMP_UP_MS, slotRampElapsedMs[i] + dtMs);
    }
    const uint8_t cap = (slotTargetSoc[i] == 80 || slotTargetSoc[i] == 90) ? slotTargetSoc[i] : 100;
    // 22/12: Mat lien ket Camera (> CAM_LINK_TIMEOUT_MS) HOAC Camera bao bi che / khong kha dung LIEN TUC
    // >= CAM_DEGRADE_CONFIRM_MS (xac nhan 5s) -> chi cap toi da 50% PWM. Camera giu ket qua 10s truoc khi bao.
    static unsigned long camOccSinceMs = 0;
    if (camOccluded) { if (camOccSinceMs == 0) camOccSinceMs = millis(); } else { camOccSinceMs = 0; }
    const bool camOccConfirmed = camOccluded && camOccSinceMs > 0 && (millis() - camOccSinceMs) >= CAM_DEGRADE_CONFIRM_MS;
    const bool camDegraded = (!camLinkOnline || camOccConfirmed);
    const bool thermalDerate = (tempProbeActive[i] && !slotTempFault[i] && temperatures[i] >= TEMP_WARN_LIMIT);
    const bool derate = camDegraded || thermalDerate;   // dung cho du doan thoi gian
    // 22/12 (yeu cau nguoi dung): mat Camera -> tran cong suat GIAM DAN 100% -> 50% (CAM_DERATE_PCT_PER_S),
    // KHONG sut ngay. Camera tro lai -> bo tran (duong ramp 50% -> 100% trong 5s ben duoi lo tang mem).
    static float camCapPct[4] = {100.0f, 100.0f, 100.0f, 100.0f};
    if (camDegraded) camCapPct[i] = max(50.0f, camCapPct[i] - CAM_DERATE_PCT_PER_S * ((float)dtMs / 1000.0f));
    else camCapPct[i] = 100.0f;
    static bool prevCamDegraded[4] = {false, false, false, false};
    if (camDegraded != prevCamDegraded[i]) {
        prevCamDegraded[i] = camDegraded;
        if (!camDegraded && slotRampElapsedMs[i] >= CHARGE_RAMP_UP_MS) {
            // Camera tro lai: tang mem 50% -> 100% trong 5s (SoC <= 70% dat dinh 100%; > 70% theo duong giam dan)
            slotRampElapsedMs[i] = CHARGE_RAMP_UP_MS / 2;
        }
        uint16_t tTaper, tFull; float socTaper;
        predictChargeEta(i, derate, tTaper, tFull, socTaper);
        Serial.printf(">> [SAC][%s] %s | SoC %.1f%% -> du doan giam cong suat sau %us (~%.0f%%), ngat sac (moc %u%%) sau %us\n",
                      SLOT_IDS[i], camDegraded ? "MAT/CHE Camera: giam dan tran ve 50% PWM" : "Camera tro lai: tang lai 100%",
                      (double)slotSocPct[i], (unsigned)tTaper, (double)socTaper, (unsigned)slotTargetSoc[i], (unsigned)tFull);
    }
    const uint8_t curPct = (uint8_t)min((float)computeChargeCurvePwm(slotSocPct[i], slotRampElapsedMs[i], cap, thermalDerate),
                                        camCapPct[i]);
    slotSocPct[i] = min((float)cap, slotSocPct[i] + (curPct / 100.0f) * SOC_FULL_RATE_PCT_PER_S * ((float)dtMs / 1000.0f));
    if (slotSocPct[i] >= (float)cap) {
        slotSocPct[i] = (float)cap;
        slotChargeFull[i] = true;
        slotApprovedForCharge[i] = false;
        slotRampElapsedMs[i] = 0;
        setChargerPower(i, 0); // Ngat PWM sac nhung KHONG tat Relay tong D22
        return false;
    }
    setChargerPower(i, (uint8_t)min((float)computeChargeCurvePwm(slotSocPct[i], slotRampElapsedMs[i], cap, thermalDerate),
                                    camCapPct[i]));
    return true;
}

// P2: CONG DUYET TRUOC KHI SAC (SENSOR FUSION + FAIL-SAFE)
void evaluateSlotApprovals() {
    const unsigned long now = millis();
    for (int i = 0; i < 4; i++) {
        const bool camSeesCar = (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i]);
        const bool hardStop = (!isOccupied[i] || !slotChargeAllowed[i] || isSlotLocked(i) || systemStopped || isEmergency || slotChargeFull[i]);
        // Cho cam day (PLUG_LOCK_MS) sau khi xe do DUNG vi tri: giu nguyen trang thai
        if (!isOccupied[i] && !camSeesCar) {
            slotPlugLockStartMs[i] = 0;
            slotPlugLockDone[i] = false;
        }
        if (!isOccupied[i] && slotAlignLatched[i]) {
            slotAlignLatched[i] = false;   // Sieu am bao xe roi o -> bo chot ALIGNED
        }
        const bool inPlugLock = (slotPlugLockStartMs[i] > 0) && ((now - slotPlugLockStartMs[i]) < PLUG_LOCK_MS);
        if (slotPlugLockStartMs[i] > 0 && !inPlugLock) {
            slotPlugLockStartMs[i] = 0;
            slotPlugLockDone[i] = true;
            Serial.printf(">> [P2] O %s: het %lus cho cam day (xe khong con do dung / bi che / mat Camera).\n",
                          SLOT_IDS[i], (unsigned long)(PLUG_LOCK_MS / 1000UL));
        }
        if (hardStop) {
            slotApprovedForCharge[i] = false;
            slotDropSinceMs[i] = 0;
            // Phien sac chi ket thuc khi xe ROI O lien tuc >= SESSION_RESET_LEAVE_MS (xem serviceSessionResetOnLeave)
        } else if (camLinkOnline) {
            if (camOccluded) {
                // Camera bi che: xu ly Y NHU mat Camera (sieu am 15s + xung moi, tran 50% PWM)
                slotDropSinceMs[i] = 0;
                if (!slotApprovedForCharge[i] && slotPlugStreak[i] >= 2) {
                    slotApprovedForCharge[i] = true;
                    Serial.printf(">> [P2][MOI] O %s: Camera bi che, sieu am xac nhan xe + xung moi thay sung da cam -> CAP SAC (tran 50%% PWM).\n", SLOT_IDS[i]);
                }
            } else {
                const bool camOccOk = hasCamOccupiedField ? camOccupied[i] : true;
                // Uu tien Camera: xe bi xoay / dich trong o (khong roi o) ma Camera bao lech hoac cheo lien tuc
                // >= ALIGN_LATCH_RELEASE_MS va o KHONG dang sac -> bo chot. Tay che ngan luc cam sac (< 3 s) van bo qua.
                if (camOccOk && !camAligned[i]) {
                    if (slotCamBadSinceMs[i] == 0) slotCamBadSinceMs[i] = now;
                    if (slotAlignLatched[i] && !slotApprovedForCharge[i] && (now - slotCamBadSinceMs[i]) >= ALIGN_LATCH_RELEASE_MS) {
                        slotAlignLatched[i] = false;
                        slotPlugLockStartMs[i] = 0;
                        slotPlugLockDone[i] = false;
                        Serial.printf(">> [P2] O %s: Camera bao %s lien tuc %lus -> BO CHOT ALIGNED (uu tien Camera).\n",
                                      SLOT_IDS[i], camAlignCode[i] == 2 ? "DO CHEO" : "DO LECH", (unsigned long)(ALIGN_LATCH_RELEASE_MS / 1000UL));
                    }
                } else {
                    slotCamBadSinceMs[i] = 0;
                }
                // Chi tu dong bat relay & sac khi xe do dung vi tri VA da cam day sac
                // Chot ALIGNED: tay che goc xe luc cam day khong lam bao lech gia
                if (!slotAlignLatched[i] && camOccOk && camAligned[i] && !isSlotAlignBlocked(i)) {
                    slotAlignLatched[i] = true;
                    Serial.printf(">> [P2] O %s: xe do thang -> CHOT ALIGNED toi khi xe roi o.\n", SLOT_IDS[i]);
                }
                const bool alignedNow = slotAlignLatched[i] || (camOccOk && camAligned[i]);
                const bool alignedCamNow = camOccOk && camAligned[i];   // Camera bao DO DUNG ngay luc nay
                if (!slotApprovedForCharge[i] && alignedNow && slotPlugLockStartMs[i] == 0 && !slotPlugLockDone[i]) {
                    slotPlugLockStartMs[i] = now;
                    Serial.printf(">> [P2] O %s: xe do dung vi tri -> CHO CAM DAY (%lus, giu nguyen khi xe van do dung).\n",
                                  SLOT_IDS[i], (unsigned long)(PLUG_LOCK_MS / 1000UL));
                }
                // 22/12 (yeu cau nguoi dung): xe VAN DO DUNG + chua cam day -> lam moi thoi gian cho lien tuc (khong het han);
                // xe sang trang thai khac / Camera bi che / mat Camera -> khong lam moi -> DEM NGUOC PLUG_LOCK_MS.
                if (slotPlugLockStartMs[i] > 0 && !slotApprovedForCharge[i] && alignedCamNow && !camCableConnected[i]) {
                    slotPlugLockStartMs[i] = now;
                }
                // Da cam day khi xe do dung -> ket thuc cho NGAY, cap sac luon (khong bat doi het thoi gian cho)
                if (slotPlugLockStartMs[i] > 0 && alignedNow && camCableConnected[i]) {
                    slotPlugLockStartMs[i] = 0;
                    slotPlugLockDone[i] = true;
                    Serial.printf(">> [P2] O %s: da cam day -> ket thuc cho, cap sac.\n", SLOT_IDS[i]);
                }
                const bool lockingNow = (slotPlugLockStartMs[i] > 0) && ((now - slotPlugLockStartMs[i]) < PLUG_LOCK_MS);
                // Chi cap dong & xuat PWM khi Camera thay xe dung vi tri + da cam day, va da het 5s khoa.
                const bool wantApprove = (alignedNow && camCableConnected[i] &&
                                         (slotApprovedForCharge[i] || (!lockingNow && slotPlugLockDone[i])));   // Xe dang sac (vd cap luc mat/che Camera) khong phai qua khoa 5s
                if (lockingNow && !slotApprovedForCharge[i]) {
                    slotDropSinceMs[i] = 0;   // Dang khoa: giu nguyen, chua cap sac
                } else if (wantApprove) {
                    slotDropSinceMs[i] = 0;
                    slotApprovedForCharge[i] = true;
                } else if (slotApprovedForCharge[i]) {
                    if (slotDropSinceMs[i] == 0) slotDropSinceMs[i] = now;
                    if ((now - slotDropSinceMs[i]) >= ALIGN_DROP_DEBOUNCE_MS) {
                        slotApprovedForCharge[i] = false;
                        slotDropSinceMs[i] = 0;
                    }
                } else {
                    slotDropSinceMs[i] = 0;
                    slotApprovedForCharge[i] = false;
                }
            }
        } else {
            // Mat tin hieu Camera (> CAM_LINK_TIMEOUT_MS = 5s): ESP32 tu van hanh.
            // - Xe DANG SAC: sac tiep, tran 50% PWM.
            // - Xe MOI: sieu am HC-SR04 xac nhan co xe (PARK_CONFIRM_MS = 15s) + xung moi thay sung DA CAM 2 lan lien tiep
            //   -> cho sac, tran 50% PWM. Xung moi bao HO MACH 2 lan -> ngat (serviceNoCamLoadProbe).
            slotDropSinceMs[i] = 0;
            if (!slotApprovedForCharge[i] && slotPlugStreak[i] >= 2) {
                slotApprovedForCharge[i] = true;
                Serial.printf(">> [P2][MOI] O %s: mat Camera, sieu am xac nhan xe + xung moi thay sung da cam -> CAP SAC (tran 50%% PWM).\n", SLOT_IDS[i]);
            }
        }

        const bool rawBadAlign = (
            camLinkOnline && !camOccluded && !slotApprovedForCharge[i] && !inPlugLock && !slotAlignLatched[i] &&
            (isOccupied[i] || camSeesCar) && !camAligned[i]
        );
        if (rawBadAlign) {
            if (slotBadAlignSinceMs[i] == 0) slotBadAlignSinceMs[i] = now;
            if ((now - slotBadAlignSinceMs[i]) >= BAD_ALIGN_CONFIRM_MS) slotPlugLockDone[i] = false;
        } else {
            slotBadAlignSinceMs[i] = 0;
        }
    }

    // Xe MOI vua duoc cap sac
    static bool prevApproved[4] = {false, false, false, false};
    for (int j = 0; j < 4; j++) {
        const bool rising = slotApprovedForCharge[j] && !prevApproved[j];
        prevApproved[j] = slotApprovedForCharge[j];
        if (!rising) continue;
        for (int i = 0; i < 4; i++) {
            if (i == j || !isSlotGunPlugged(i) || slotChargeFull[i] || !slotChargeSessionInit[i]) continue;
            if (chargerBreathMode[i] || manualChargerPwm[i] >= 0) continue;
            const uint8_t curPct = (uint8_t)chargingPower[i];
            if (curPct == 0) continue;
            const uint8_t dipPct = (uint8_t)((curPct * NEW_PLUG_DIP_PCT) / 100U);
            // Ramp la tuyen tinh 0 -> 100% trong CHARGE_RAMP_UP_MS: dua ramp ve dung muc dipPct, het giu se tang lai ~10%/s
            const unsigned long dipRampMs = ((unsigned long)CHARGE_RAMP_UP_MS * dipPct) / 100UL;
            if (slotRampElapsedMs[i] > dipRampMs) slotRampElapsedMs[i] = dipRampMs;
            slotDipHoldUntilMs[i] = now + NEW_PLUG_DIP_HOLD_MS;
            if (slotDipHoldUntilMs[i] == 0) slotDipHoldUntilMs[i] = 1;
            setChargerPower(i, dipPct);
            Serial.printf(">> [SAC][%s] Xe moi cam sac o %s -> HA AP %u%% -> %u%%, giu %lus roi tang dan lai.\n",
                          SLOT_IDS[i], SLOT_IDS[j], (unsigned)curPct, (unsigned)dipPct,
                          (unsigned long)(NEW_PLUG_DIP_HOLD_MS / 1000UL));
        }
    }
}

// O bi KHOA: (1) loi cam bien nhiet DS18B20, hoac (2) HC-SR04 loi phan cung VA khong co Camera tin cay (mat/che).
// O khoa: khong cap sac, khong dong relay tong, Camera tinh nhu o da day -> khong mo barie cho xe VAO; 4/4 khoa = khoa ca bai.
bool isSlotSensorBlind(int i) {
    if (i < 0 || i >= 4) return false;
    const bool camTrust = camLinkOnline && !camOccluded && hasCamOccupiedField;
    return slotUltraFault[i] && !camTrust;
}

bool isSlotLocked(int i) {
    if (i < 0 || i >= 4) return false;
    return slotTempFault[i] || isSlotSensorBlind(i);
}

bool isSlotAlignBlocked(int i) {
    if (i < 0 || i >= 4) return false;
    return slotBadAlignSinceMs[i] > 0 && (millis() - slotBadAlignSinceMs[i]) >= BAD_ALIGN_CONFIRM_MS;
}

bool isSlotOccludedBlocked(int i) {
    if (i < 0 || i >= 4) return false;
    return (!camLinkOnline || camOccluded) && isOccupied[i] && slotChargeAllowed[i] && !isSlotLocked(i) && !slotApprovedForCharge[i];
}

bool isSlotWaitingCamera(int i) {
    if (i < 0 || i >= 4) return false;
    return camLinkOnline && !camOccluded && isOccupied[i] && slotChargeAllowed[i] && !isSlotLocked(i)
           && !slotApprovedForCharge[i] && !isSlotAlignBlocked(i);
}

bool isSlotGunPlugged(int i) {
    if (i < 0 || i >= 4) return false;
    return slotApprovedForCharge[i];
}

// THEO DOI LY DO NGAT SAC (chot 21/12/2026): chi danh dau khi xe CON trong o va CHUA day.
//  MANUAL: nguoi dung/admin bam Dung sac (pillarState STOP -> slotChargeAllowed=false)
//  RELAY : relay tong D22 bi cat vi su co (dung khan P0, he thong STOP, o bi khoa, tat relay tay) trong luc dang co phien sac
//  UNPLUG: mat cap sac con lai (Camera thay rut sung / xung moi bao HO MACH / xe dich khoi vi tri)
// Xoa khi: sac lai, dat moc day (CHARGED) hoac xe roi o.
void serviceStopReasonTracking() {
    static bool prevApproved[4] = {false, false, false, false};
    static unsigned long relayOpenSinceMs = 0;           // Chong nhay: relay dong tre 1 vong loop sau khi cap sac
    const bool relayOpen = (!relayCurrentlyClosed || manualRelayMode == 0);
    if (!relayOpen) relayOpenSinceMs = 0; else if (relayOpenSinceMs == 0) relayOpenSinceMs = millis();
    for (int i = 0; i < 4; i++) {
        const bool approved = slotApprovedForCharge[i];
        const uint8_t before = slotStopReason[i];
        if (!isOccupied[i] || slotChargeFull[i] || !slotChargeSessionInit[i]) {
            slotStopReason[i] = STOP_NONE;
        } else if (approved && !prevApproved[i]) {
            slotStopReason[i] = STOP_NONE;                       // Cap sac lai -> bo DISCHARGED
        } else if (!approved && prevApproved[i]) {
            if (!slotChargeAllowed[i])                                          slotStopReason[i] = STOP_MANUAL;
            else if (isEmergency || systemStopped || isSlotLocked(i) || manualRelayMode == 0) slotStopReason[i] = STOP_RELAY;
            else                                                                slotStopReason[i] = STOP_UNPLUG;
        } else if (approved && relayOpenSinceMs > 0 && (millis() - relayOpenSinceMs) >= 1500UL) {
            slotStopReason[i] = STOP_RELAY;                      // Van cap PWM nhung relay tong HO > 1.5s -> khong co dong sac
        } else if (approved && relayOpenSinceMs == 0 && slotStopReason[i] == STOP_RELAY) {
            slotStopReason[i] = STOP_NONE;                       // Relay dong lai -> sac tiep
        }
        prevApproved[i] = approved;
        if (slotStopReason[i] != before && slotStopReason[i] != STOP_NONE) {
            Serial.printf(">> [SAC][%s] NGAT SAC giua chung -> DISCHARGED (%s)\n", SLOT_IDS[i], STOP_REASON_STR[slotStopReason[i]]);
        }
    }
}

// Xe ROI O lien tuc >= SESSION_RESET_LEAVE_MS -> ket thuc phien (xoa "pin day", SoC); xe vao lai = PHIEN SAC MOI.
// Rut sung khong ket thuc phien; xe roi o < 5s (nhieu sieu am / tay che) cung khong.
unsigned long slotLeaveSinceMs[4] = {0, 0, 0, 0};
void serviceSessionResetOnLeave() {
    const unsigned long now = millis();
    for (int i = 0; i < 4; i++) {
        const bool hasSession = slotChargeSessionInit[i] || slotChargeFull[i] || slotTargetSoc[i] != 100;
        if (!hasSession || isOccupied[i]) { slotLeaveSinceMs[i] = 0; continue; }
        if (slotLeaveSinceMs[i] == 0) { slotLeaveSinceMs[i] = now; continue; }
        if (now - slotLeaveSinceMs[i] >= SESSION_RESET_LEAVE_MS) {
            slotChargeSessionInit[i] = false;
            slotChargeFull[i] = false;
            slotSocPct[i] = 0.0f;
            slotRampElapsedMs[i] = 0;
            slotTargetSoc[i] = 100;
            slotLeaveSinceMs[i] = 0;
            Serial.printf(">> [PHIEN][%s] Xe roi o >= %lus -> ket thuc phien sac; xe vao lai se sac phien moi.\n",
                          SLOT_IDS[i], (unsigned long)(SESSION_RESET_LEAVE_MS / 1000UL));
        }
    }
}

