// 12B. NGAT CUNG IRAM_ATTR & DOC SIEU AM HC-SR04 LUAN PHIEN 4 KENH
portMUX_TYPE      ultraIsrMux       = portMUX_INITIALIZER_UNLOCKED;
volatile int8_t   ultraIsrActiveIdx = -1;
volatile bool     ultraIsrRose      = false;
volatile bool     ultraIsrFell      = false;
volatile int64_t  ultraIsrRiseUs    = 0;
volatile int64_t  ultraIsrFallUs    = 0;

static inline void IRAM_ATTR handleEchoEdgeISR(uint8_t idx) {
    if (ultraIsrActiveIdx != (int8_t)idx) return;
    const int64_t t = esp_timer_get_time();
    // Doc thanh ghi GPIO truc tiep trong IRAM (ho tro ca GPIO < 32 va D35 >= 32 qua GPIO_IN1_REG)
    const uint32_t lvl = readGpioFast(PIN_ECHO[idx]);
    if (lvl) {
        if (!ultraIsrRose) {
            ultraIsrRiseUs = t;
            ultraIsrRose = true;
        }
    } else {
        if (ultraIsrRose && !ultraIsrFell) {
            ultraIsrFallUs = t;
            ultraIsrFell = true;
        }
    }
}

void IRAM_ATTR isrEcho0() { handleEchoEdgeISR(0); }
void IRAM_ATTR isrEcho1() { handleEchoEdgeISR(1); }
void IRAM_ATTR isrEcho2() { handleEchoEdgeISR(2); }
void IRAM_ATTR isrEcho3() { handleEchoEdgeISR(3); }

void attachUltrasonicEchoInterrupts() {
    typedef void (*IsrFn)();
    const IsrFn fns[4] = {isrEcho0, isrEcho1, isrEcho2, isrEcho3};
    const int n = min(ACTIVE_ULTRASONIC_COUNT, 4);
    for (int i = 0; i < n; i++) {
        attachInterrupt(digitalPinToInterrupt(PIN_ECHO[i]), fns[i], CHANGE);
    }
}

void readSingleUltrasonicOnce(int idx, float tempC, uint8_t &outStatus, float &outCm) {
    outStatus = ULTRA_OUT_OF_RANGE;
    outCm = 200.0f;
    if (idx < 0 || idx >= min(ACTIVE_ULTRASONIC_COUNT, 4)) return;

    const uint8_t trigPin = PIN_TRIG[idx];
    const uint8_t echoPin = PIN_ECHO[idx];

    // 1. Cho toi da 45ms de rieng chan ECHO[idx] ha LOW (xong duoi xung timeout ~38ms tu luot truoc neu co)
    const int64_t waitLowStart = esp_timer_get_time();
    while ((esp_timer_get_time() - waitLowStart) < 45000LL) {
        if (readGpioFast(echoPin) == 0U) break;
        serviceBarrierServo();
        yield();
    }
    if (readGpioFast(echoPin) != 0U) {
        outStatus = ULTRA_HW_FAULT; // ECHO ket cung o HIGH > 45ms -> chap/hong chan ECHO nay
        return;
    }

    // 2. Kich hoat ngat cung IRAM_ATTR cho dung kenh idx, phat DUNG 1 xung TRIG 10us tren PIN_TRIG[idx]
    portENTER_CRITICAL(&ultraIsrMux);
    ultraIsrRose = false;
    ultraIsrFell = false;
    ultraIsrRiseUs = 0;
    ultraIsrFallUs = 0;
    ultraIsrActiveIdx = (int8_t)idx;
    portEXIT_CRITICAL(&ultraIsrMux);

    digitalWrite(trigPin, LOW);
    delayMicroseconds(2);
    digitalWrite(trigPin, HIGH);
    delayMicroseconds(10);
    digitalWrite(trigPin, LOW);

    // 3. Cho ngat cung bat canh len & canh xuong trong cua so ECHO_WINDOW_US (18ms):
    //    - Khong bi sai so do Wi-Fi/ESP-NOW/FreeRTOS vi moc thoi gian duoc chot bang IRAM_ATTR (< 1us!)
    //    - Khong len HIGH sau 3.5ms -> CHAC CHAN dut day / mat nguon 5V / sai chan TRIG
    const int64_t scanStart = esp_timer_get_time();
    int64_t lastSvcUs = scanStart;
    while (true) {
        if (ultraIsrFell) break;
        const int64_t nowUs = esp_timer_get_time();
        const int64_t elapsed = nowUs - scanStart;
        if (!ultraIsrRose && elapsed >= 3500LL) break;
        if (elapsed >= (int64_t)ECHO_WINDOW_US) break;
        if ((nowUs - lastSvcUs) >= 2000LL) {
            serviceBarrierServo();
            serviceChargerBreathing();
            lastSvcUs = nowUs;
        }
    }

    bool rose = false;
    bool fell = false;
    int64_t riseUs = 0;
    int64_t fallUs = 0;
    portENTER_CRITICAL(&ultraIsrMux);
    ultraIsrActiveIdx = -1;
    rose = ultraIsrRose;
    fell = ultraIsrFell;
    riseUs = ultraIsrRiseUs;
    fallUs = ultraIsrFallUs;
    portEXIT_CRITICAL(&ultraIsrMux);

    // 4. Quy doi thoi gian -> khoang cach co bu van toc am thanh theo nhiet do thuc DS18B20:
    //    v(T) = 331.3 + 0.606 * T (m/s) => d(cm) = dur(us) * v(T) * 0.0001 / 2.0
    if (!rose) {
        outStatus = ULTRA_HW_FAULT;
        outCm = 200.0f;
    } else if (!fell || fallUs <= riseUs) {
        outStatus = ULTRA_OUT_OF_RANGE;
        outCm = 200.0f;
    } else {
        const float tUse = (tempC >= 5.0f && tempC <= 60.0f) ? tempC : 25.0f;
        const float speedCmPerUs = (331.3f + 0.606f * tUse) * 0.0001f;
        const float d = (float)(fallUs - riseUs) * speedCmPerUs * 0.5f;
        if (d < 1.0f) {
            outStatus = ULTRA_HW_FAULT;
            outCm = 200.0f;
        } else if (d > 200.0f) {
            outStatus = ULTRA_OUT_OF_RANGE;
            outCm = 200.0f;
        } else {
            outStatus = ULTRA_OK_DIST;
            outCm = d;
        }
    }
}

// Bo loc 4 tang (3 xung xen ke A01->A03->A02->A04 bang ngat cung IRAM_ATTR + bu nhiet do DS18B20
// + Median-3/Inlier + Kalman 1D + chot nhanh 0.1cm + phan biet OOR vs HW_FAULT)!
static inline float applyUltraCal(int i, float rawCm) {
    if (i < 0 || i >= 4) return rawCm;
    return constrain(ultraCalGain[i] * rawCm + ultraCalOffsetCm[i], 1.0f, 200.0f);
}

void loadUltraCalibration() {
    Preferences pr;
    if (!pr.begin("sepcs_cal", true)) {
        Serial.println("[CAL] HC-SR04: chua hieu chinh (gain=1.000, offset=+0.00 cm ca 4 o). Go CAL SHOW de xem huong dan.");
        return;
    }
    for (int i = 0; i < 4; i++) {
        char kg[4], ko[4];
        snprintf(kg, sizeof(kg), "g%d", i);
        snprintf(ko, sizeof(ko), "o%d", i);
        const float g = pr.getFloat(kg, 1.0f), o = pr.getFloat(ko, 0.0f);
        const bool ok = (g >= ULTRA_CAL_MIN_GAIN && g <= ULTRA_CAL_MAX_GAIN && fabsf(o) <= 30.0f);
        ultraCalGain[i] = ok ? g : 1.0f;
        ultraCalOffsetCm[i] = ok ? o : 0.0f;
    }
    pr.end();
    Serial.printf("[CAL] HC-SR04: A01 %.3fx%+.2f | A02 %.3fx%+.2f | A03 %.3fx%+.2f | A04 %.3fx%+.2f cm\n",
                  ultraCalGain[0], ultraCalOffsetCm[0], ultraCalGain[1], ultraCalOffsetCm[1],
                  ultraCalGain[2], ultraCalOffsetCm[2], ultraCalGain[3], ultraCalOffsetCm[3]);
}

void saveUltraCalibration(int i) {
    Preferences pr;
    if (!pr.begin("sepcs_cal", false)) { Serial.println("[CAL] LOI: khong mo duoc NVS."); return; }
    char kg[4], ko[4];
    snprintf(kg, sizeof(kg), "g%d", i);
    snprintf(ko, sizeof(ko), "o%d", i);
    pr.putFloat(kg, ultraCalGain[i]);
    pr.putFloat(ko, ultraCalOffsetCm[i]);
    pr.end();
}

// Do THO (chua hieu chinh) 15 xung lien tiep, lay trung vi; can >= 6 xung hop le
bool measureUltraRawMedian(int i, float &outCm, int &outValid) {
    float v[15];
    int n = 0;
    for (int k = 0; k < 15; k++) {
        uint8_t st = ULTRA_OUT_OF_RANGE;
        float cm = 200.0f;
        readSingleUltrasonicOnce(i, slotLiveTempOk[i] ? slotLiveTempC[i] : 25.0f, st, cm);
        if (st == ULTRA_OK_DIST) v[n++] = cm;
        waitWhileServicing(ULTRASONIC_INTER_PING_MS);
    }
    outValid = n;
    if (n < 6) return false;
    for (int a = 1; a < n; a++) {
        const float key = v[a];
        int b = a;
        while (b > 0 && v[b - 1] > key) { v[b] = v[b - 1]; b--; }
        v[b] = key;
    }
    outCm = (n % 2) ? v[n / 2] : 0.5f * (v[n / 2 - 1] + v[n / 2]);
    return true;
}

// Lenh Serial: CAL A01 <cm thuc> | CAL SHOW | CAL RESET A01 | CAL RESET ALL
// Do 1 moc hieu chinh cho 1 o (diem 1: bu offset; diem 2 cach >= 4cm: tinh gain + offset), luu NVS
bool calApplyPoint(int slot, float trueCm) {
    float rawCm = 0.0f;
    int valid = 0;
    if (!measureUltraRawMedian(slot, rawCm, valid)) {
        Serial.printf("[CAL] LOI: %s chi co %d/15 xung hop le — chinh lai tam phan xa / huong cam bien roi thu lai.\n",
                      SLOT_IDS[slot], valid);
        return false;
    }
    if (ultraCalP1Raw[slot] <= 0.0f || fabsf(trueCm - ultraCalP1True[slot]) < ULTRA_CAL_MIN_SPAN_CM) {
        // Diem 1 (hoac do lai cung moc): chi bu offset
        ultraCalP1Raw[slot] = rawCm;
        ultraCalP1True[slot] = trueCm;
        ultraCalGain[slot] = 1.0f;
        ultraCalOffsetCm[slot] = trueCm - rawCm;
        saveUltraCalibration(slot);
        Serial.printf("[CAL] %s diem 1: do tho %.2f cm (%d/15 xung) -> thuc %.2f cm => offset %+.2f cm. Dat tam o moc thu 2 (cach >= 4cm) roi go CAL %s <cm>.\n",
                      SLOT_IDS[slot], rawCm, valid, trueCm, ultraCalOffsetCm[slot], SLOT_IDS[slot]);
        return true;
    }
    const float g = (trueCm - ultraCalP1True[slot]) / (rawCm - ultraCalP1Raw[slot]);
    if (!(g >= ULTRA_CAL_MIN_GAIN && g <= ULTRA_CAL_MAX_GAIN)) {
        Serial.printf("[CAL] LOI: gain %.3f ngoai 0.80..1.25 (do tho %.2f / %.2f cm) — kiem tra lai thuoc do / tam phang. Giu offset diem 1.\n",
                      g, ultraCalP1Raw[slot], rawCm);
        return false;
    }
    ultraCalGain[slot] = g;
    ultraCalOffsetCm[slot] = ultraCalP1True[slot] - g * ultraCalP1Raw[slot];
    ultraCalP1Raw[slot] = 0.0f;
    ultraCalP1True[slot] = 0.0f;
    saveUltraCalibration(slot);
    Serial.printf("[CAL] %s xong 2 diem: gain=%.3f offset=%+.2f cm (da luu NVS, giu sau khi mat dien / nap lai).\n",
                  SLOT_IDS[slot], ultraCalGain[slot], ultraCalOffsetCm[slot]);
    return true;
}

// ===== Hieu chuan nhiet do DS18B20 (offset 1 diem) =====
void loadTempCalibration() {
    Preferences pr;
    if (pr.begin("sepcs_tcal", true)) {
        for (int i = 0; i < 4; i++) {
            char k[4];
            snprintf(k, sizeof(k), "t%d", i);
            const float o = pr.getFloat(k, 0.0f);
            tempOffsetC[i] = (fabsf(o) <= TCAL_MAX_OFFSET_C) ? o : 0.0f;
        }
        pr.end();
    }
    Serial.printf("[TCAL] DS18B20 offset: A01 %+.2f | A02 %+.2f | A03 %+.2f | A04 %+.2f C\n",
                  tempOffsetC[0], tempOffsetC[1], tempOffsetC[2], tempOffsetC[3]);
}

void saveTempCalibration() {
    Preferences pr;
    if (!pr.begin("sepcs_tcal", false)) { Serial.println("[TCAL] LOI: khong mo duoc NVS."); return; }
    for (int i = 0; i < 4; i++) {
        char k[4];
        snprintf(k, sizeof(k), "t%d", i);
        pr.putFloat(k, tempOffsetC[i]);
    }
    pr.end();
}

// Tinh offset tu trung binh tho: AUTO -> dua 4 dau do ve TRUNG VI (cung khong khi, khong sac); REF -> ve nhiet ke chuan
// Tra ve so dau do duoc hieu chuan; dau do thieu mau hoac lech > TCAL_MAX_OFFSET_C thi giu offset cu.
int tcalComputeOffsets(const float* avg, const bool* ok, float refC, float* outOff) {
    float v[4];
    int n = 0;
    for (int i = 0; i < 4; i++) if (ok[i]) v[n++] = avg[i];
    if (n == 0) return 0;
    for (int a = 1; a < n; a++) { const float x = v[a]; int b = a; while (b > 0 && v[b - 1] > x) { v[b] = v[b - 1]; b--; } v[b] = x; }
    const float target = isnan(refC) ? ((n % 2) ? v[n / 2] : 0.5f * (v[n / 2 - 1] + v[n / 2])) : refC;
    int done = 0;
    for (int i = 0; i < 4; i++) {
        if (!ok[i]) continue;
        const float o = target - avg[i];
        if (fabsf(o) > TCAL_MAX_OFFSET_C) continue;
        outOff[i] = o;
        done++;
    }
    return done;
}

// Goi sau moi lan doc xong 4 dau do: lay du TCAL_SAMPLES lan thi tinh va luu offset
void serviceTempCalibration() {
    if (tcalSamplesLeft == 0) return;
    if (--tcalSamplesLeft > 0) return;
    float avg[4];
    bool ok[4];
    for (int i = 0; i < 4; i++) {
        ok[i] = tcalCnt[i] >= TCAL_SAMPLES / 2;
        avg[i] = ok[i] ? tcalAcc[i] / tcalCnt[i] : 0.0f;
    }
    float off[4] = {tempOffsetC[0], tempOffsetC[1], tempOffsetC[2], tempOffsetC[3]};
    const int done = tcalComputeOffsets(avg, ok, tcalRefC, off);
    for (int i = 0; i < 4; i++) {
        if (!ok[i]) Serial.printf("[TCAL] %s: thieu mau (%u) -> giu offset cu.\n", SLOT_IDS[i], tcalCnt[i]);
        else if (off[i] == tempOffsetC[i] && fabsf(tempOffsetC[i] - ((isnan(tcalRefC) ? 0.0f : tcalRefC) - avg[i])) > TCAL_MAX_OFFSET_C)
            Serial.printf("[TCAL] %s: tho %.2f C lech qua %.0f C -> kiem tra dau do / vi tri, giu offset cu.\n", SLOT_IDS[i], avg[i], TCAL_MAX_OFFSET_C);
        else Serial.printf("[TCAL] %s: tho %.2f C -> offset %+.2f C -> %.2f C\n", SLOT_IDS[i], avg[i], off[i], avg[i] + off[i]);
        tempOffsetC[i] = off[i];
    }
    saveTempCalibration();
    Serial.printf("[TCAL] Xong (%s): %d/4 dau do, da luu NVS.\n", isnan(tcalRefC) ? "AUTO ve trung vi" : "REF nhiet ke chuan", done);
}

// TCAL | TCAL SHOW | TCAL AUTO | TCAL REF <C> | TCAL A01 <offset> | TCAL RESET
void handleTempCalCommand(String cmd) {
    cmd.trim();
    cmd.toUpperCase();
    String rest = cmd.substring(4);
    rest.trim();
    if (rest.length() == 0 || rest == "SHOW") {
        for (int i = 0; i < 4; i++)
            Serial.printf("[TCAL] %s: tho %.2f C | offset %+.2f C | hien thi %.2f C%s\n", SLOT_IDS[i], slotRawTempC[i], tempOffsetC[i],
                          slotRawTempC[i] + tempOffsetC[i], slotLiveTempOk[i] ? "" : " (chua doc duoc)");
        Serial.println("[TCAL] TCAL AUTO: 4 dau do cung khong khi, KHONG sac -> can ve trung vi (8 s).");
        Serial.println("[TCAL] TCAL REF 25.0: dat 4 dau do canh nhiet ke chuan -> can ve 25.0 C. TCAL A01 -1.5 | TCAL RESET");
        return;
    }
    if (rest == "RESET") {
        for (int i = 0; i < 4; i++) tempOffsetC[i] = 0.0f;
        saveTempCalibration();
        Serial.println("[TCAL] Da xoa offset ca 4 dau do.");
        return;
    }
    if (rest == "AUTO" || rest.startsWith("REF")) {
        float ref = NAN;
        if (rest.startsWith("REF")) {
            ref = rest.substring(3).toFloat();
            if (ref < -10.0f || ref > 60.0f) { Serial.println("[TCAL] LOI: TCAL REF <C>, -10..60. Vd: TCAL REF 25.0"); return; }
        }
        for (int i = 0; i < 4; i++) { tcalAcc[i] = 0.0f; tcalCnt[i] = 0; }
        tcalRefC = ref;
        tcalSamplesLeft = TCAL_SAMPLES;
        Serial.printf("[TCAL] Dang lay %u mau (~%u s)...\n", TCAL_SAMPLES, TCAL_SAMPLES);
        return;
    }
    for (int i = 0; i < 4; i++) {
        if (rest.startsWith(SLOT_IDS[i])) {
            const float o = rest.substring(3).toFloat();
            if (fabsf(o) > TCAL_MAX_OFFSET_C) { Serial.printf("[TCAL] LOI: |offset| <= %.0f C.\n", TCAL_MAX_OFFSET_C); return; }
            tempOffsetC[i] = o;
            saveTempCalibration();
            Serial.printf("[TCAL] %s offset %+.2f C (da luu NVS).\n", SLOT_IDS[i], o);
            return;
        }
    }
    Serial.println("[TCAL] LOI: lenh khong hop le. Go TCAL de xem huong dan.");
}

void handleUltraCalCommand(String cmd) {
    cmd.trim();
    cmd.toUpperCase();
    if (cmd == "CAL" || cmd == "CAL SHOW") {
        for (int i = 0; i < 4; i++) {
            Serial.printf("[CAL] %s: gain=%.3f offset=%+.2f cm%s\n", SLOT_IDS[i], ultraCalGain[i], ultraCalOffsetCm[i],
                          ultraCalP1Raw[i] > 0.0f ? " (da co diem 1, cho diem 2)" : "");
        }
        Serial.println("[CAL] Cach dung: dat tam phang vuong goc, do bang thuoc tu mat cam bien -> CAL A01 8 roi CAL A01 18");
        Serial.println("[CAL] Ca 4 o mot lan: 1 tam phang ngang qua 4 o -> CAL ALL 8 roi CAL ALL 18");
        return;
    }
    const bool isReset = cmd.startsWith("CAL RESET");
    String rest = cmd.substring(isReset ? 9 : 3);
    rest.trim();
    if (isReset && rest == "ALL") {
        for (int i = 0; i < 4; i++) {
            ultraCalGain[i] = 1.0f; ultraCalOffsetCm[i] = 0.0f; ultraCalP1Raw[i] = 0.0f; ultraCalP1True[i] = 0.0f;
            saveUltraCalibration(i);
        }
        Serial.println("[CAL] Da xoa hieu chinh ca 4 o.");
        return;
    }
    if (!isReset && rest.startsWith("ALL")) {
        // CAL ALL <cm>: 1 tam phang dat ngang qua ca 4 o o cung khoang cach -> do & hieu chinh 4 o mot lan
        const float allCm = rest.substring(3).toFloat();
        if (allCm < 3.0f || allCm > 150.0f) {
            Serial.println("[CAL] LOI: CAL ALL <cm>, khoang cach thuc 3..150 cm. Vd: CAL ALL 8");
            return;
        }
        int ok = 0;
        const int n = min(ACTIVE_ULTRASONIC_COUNT, 4);
        for (int i = 0; i < n; i++) ok += calApplyPoint(i, allCm) ? 1 : 0;
        Serial.printf("[CAL] CAL ALL %.1f cm: %d/%d o thanh cong.\n", allCm, ok, n);
        return;
    }
    int slot = -1;
    for (int i = 0; i < 4; i++) {
        if (rest.startsWith(SLOT_IDS[i]) || (rest.length() > 0 && rest.charAt(0) == (char)('1' + i) && (rest.length() == 1 || rest.charAt(1) == ' '))) {
            slot = i;
            break;
        }
    }
    if (slot < 0 || slot >= min(ACTIVE_ULTRASONIC_COUNT, 4)) {
        Serial.println("[CAL] LOI: chon o A01..A04. Vd: CAL A01 8");
        return;
    }
    if (isReset) {
        ultraCalGain[slot] = 1.0f; ultraCalOffsetCm[slot] = 0.0f; ultraCalP1Raw[slot] = 0.0f; ultraCalP1True[slot] = 0.0f;
        saveUltraCalibration(slot);
        Serial.printf("[CAL] Da xoa hieu chinh %s.\n", SLOT_IDS[slot]);
        return;
    }
    const int sp = rest.indexOf(' ');
    const float trueCm = (sp > 0) ? rest.substring(sp + 1).toFloat() : 0.0f;
    if (trueCm < 3.0f || trueCm > 150.0f) {
        Serial.println("[CAL] LOI: khoang cach thuc phai 3..150 cm. Vd: CAL A01 8");
        return;
    }
    calApplyPoint(slot, trueCm);
}

static float medianOfSamples(const float* v, size_t cnt) {
    float t[ULTRASONIC_BURST_SAMPLES];
    for (size_t k = 0; k < cnt; k++) t[k] = v[k];
    for (size_t a = 1; a < cnt; a++) { float x = t[a]; size_t b = a; while (b > 0 && t[b - 1] > x) { t[b] = t[b - 1]; --b; } t[b] = x; }
    return (cnt % 2 == 1) ? t[cnt / 2] : 0.5f * (t[cnt / 2 - 1] + t[cnt / 2]);
}

// Kiem tra nhieu cheo sau moi luot ban (dung so do tham chieu = median rieng tung o trong luot nay)
static_assert(ULTRASONIC_BURST_SAMPLES == 3, "updateUltraCrosstalk dung mang [4][3]");
// Tham so dang con tro (Arduino tu sinh prototype o dau file, truoc khi hang ULTRASONIC_BURST_SAMPLES duoc khai bao)
void updateUltraCrosstalk(float (*samples)[3], const size_t* validCount, int n) {
    // Tham chieu moi o = so do da loc gan nhat (Kalman); chua co thi dung median luot nay.
    // (Median luot de bi keo lech khi 2/3 xung cung bi nhieu; o hay mat vong nhu A01 thuong khong du 2 xung.)
    float med[4]; bool hasMed[4];
    for (int i = 0; i < 4; i++) {
        if (i < n && ultraHasState[i]) { hasMed[i] = true; med[i] = ultraKfX[i]; }
        else { hasMed[i] = (i < n && validCount[i] >= 2); med[i] = hasMed[i] ? medianOfSamples(samples[i], validCount[i]) : 0.0f; }
    }
    for (int i = 0; i < n; i++) {
        if (!hasMed[i]) continue;
        for (size_t k = 0; k < validCount[i]; k++) {
            const float x = samples[i][k];
            int8_t src = -1;
            if (fabsf(x - med[i]) > XTALK_OWN_DEV_CM) {
                for (int j = 0; j < n; j++) {
                    if (j == i || !hasMed[j] || fabsf(med[j] - med[i]) <= XTALK_OWN_DEV_CM) continue;
                    if (fabsf(x - med[j]) <= XTALK_MATCH_CM) { src = (int8_t)j; break; }
                }
            }
            ultraXtalkRate[i] += XTALK_EWMA_ALPHA * ((src >= 0 ? 1.0f : 0.0f) - ultraXtalkRate[i]);
            if (src >= 0) { ultraXtalkFrom[i] = src; ultraXtalkHits[i]++; }
        }
        if (!ultraXtalkFault[i] && ultraXtalkRate[i] >= XTALK_ON_RATE) {
            ultraXtalkFault[i] = true;
            Serial.printf(">> [SIEU AM][%s] NHIEU CHEO: bat tieng vong cua %s (%.0f%% xung) -> kiem tra huong lap / vat chan giua 2 cam bien.\n",
                          SLOT_IDS[i], ultraXtalkFrom[i] >= 0 ? SLOT_IDS[ultraXtalkFrom[i]] : "?", ultraXtalkRate[i] * 100.0f);
        } else if (ultraXtalkFault[i]) {
            if (ultraXtalkRate[i] <= XTALK_OFF_RATE) {
                if (ultraXtalkLowSinceMs[i] == 0) ultraXtalkLowSinceMs[i] = millis();
                if (millis() - ultraXtalkLowSinceMs[i] >= XTALK_CLEAR_HOLD_MS) {
                    ultraXtalkFault[i] = false;
                    ultraXtalkLowSinceMs[i] = 0;
                    Serial.printf(">> [SIEU AM][%s] Het nhieu cheo (thap lien tuc 30 s).\n", SLOT_IDS[i]);
                }
            } else {
                ultraXtalkLowSinceMs[i] = 0;
            }
        }
    }
}

void measureAllUltrasonicFiltered3Stage(uint8_t outStatus[4], float outCm[4]) {
    const unsigned long scanMs = millis();
    const int n = min(ACTIVE_ULTRASONIC_COUNT, 4);
    static const uint8_t kScanOrder[4] = {0, 2, 1, 3}; // Ban xen ke cach xa nhau (A01->A03->A02->A04) khu tuyet doi doi am!
    float samples[4][ULTRASONIC_BURST_SAMPLES] = {};
    size_t validCount[4] = {0, 0, 0, 0};
    bool sawAnyAlive[4] = {false, false, false, false};

    for (size_t s = 0; s < ULTRASONIC_BURST_SAMPLES; ++s) {
        for (int ord = 0; ord < 4; ++ord) {
            const int i = (int)kScanOrder[ord];
            if (i >= n) continue;

            const unsigned long pingStartMs = millis();
            const float slotTempC = slotLiveTempOk[i] ? slotLiveTempC[i] : 25.0f;
            uint8_t pingSt = ULTRA_OUT_OF_RANGE;
            float pingCm = 200.0f;
            readSingleUltrasonicOnce(i, slotTempC, pingSt, pingCm);

            if (pingSt == ULTRA_OK_DIST) {
                sawAnyAlive[i] = true;
                samples[i][validCount[i]++] = applyUltraCal(i, pingCm);
            } else if (pingSt == ULTRA_OUT_OF_RANGE) {
                sawAnyAlive[i] = true;
            }

            // Dam bao khoang lang am thanh >= ULTRASONIC_INTER_PING_MS (28ms) truoc khi ban cam bien ke tiep
            const unsigned long elapsedMs = millis() - pingStartMs;
            if (elapsedMs < ULTRASONIC_INTER_PING_MS) {
                waitWhileServicing(ULTRASONIC_INTER_PING_MS - elapsedMs);
            } else {
                serviceBarrierServo();
            }
        }
    }

    updateUltraCrosstalk(samples, validCount, n);

    for (int i = 0; i < 4; i++) {
        if (i >= n) {
            outStatus[i] = ULTRA_OUT_OF_RANGE;
            outCm[i] = 200.0f;
            continue;
        }
        const size_t cnt = validCount[i];
        bool burstConsistent = false;
        float burstEstimateCm = 200.0f;
        if (cnt >= 2) {
            // Tang 1: Sap xep + Median-3 + loai ngoai lai (> 2.5cm quanh median) -> Trung binh inlier
            for (size_t a = 1; a < cnt; ++a) {
                const float key = samples[i][a];
                size_t b = a;
                while (b > 0 && samples[i][b - 1] > key) {
                    samples[i][b] = samples[i][b - 1];
                    --b;
                }
                samples[i][b] = key;
            }
            const float medianCm = (cnt % 2 == 1)
                ? samples[i][cnt / 2]
                : 0.5f * (samples[i][cnt / 2 - 1] + samples[i][cnt / 2]);

            float inlierSum = 0.0f;
            size_t inlierCnt = 0;
            for (size_t k = 0; k < cnt; ++k) {
                if (fabsf(samples[i][k] - medianCm) <= ULTRASONIC_INLIER_TOL_CM) {
                    inlierSum += samples[i][k];
                    ++inlierCnt;
                }
            }
            if (inlierCnt >= 2) {
                burstConsistent = true;
                burstEstimateCm = inlierSum / (float)inlierCnt;
                ultraLastRawCm[i] = burstEstimateCm;
            }
        } else if (cnt == 1 && ultraHasState[i] && fabsf(samples[i][0] - ultraKfX[i]) <= ULTRASONIC_INLIER_TOL_CM) {
            // Chi 1 xung hop le nhung sat so Kalman dang co (<= 2.5cm) -> nhan, khong HELD (o vong yeu nhu A01)
            burstConsistent = true;
            burstEstimateCm = samples[i][0];
            ultraLastRawCm[i] = burstEstimateCm;
        }

        if (burstConsistent) {
            // Tang 2 & 3: Innovation Gating (chong nhay gia 1 chu ky, chot nhanh so thuc o chu ky 2) + Kalman 1D + 0.1cm!
            ultraMissCount[i] = 0;
            const bool inServoGrace = servoActive || (servoLastActiveMs > 0 && (millis() - servoLastActiveMs) < 900UL);
            if (!ultraHasState[i]) {
                ultraKfX[i] = burstEstimateCm;
                ultraKfP[i] = 0.65f;
                ultraJumpStreak[i] = 0;
                ultraDisplayCm[i] = roundf(burstEstimateCm * 10.0f) / 10.0f;
                ultraHasState[i] = true;
            } else if (!inServoGrace) {
                const float innov = burstEstimateCm - ultraKfX[i];
                const float absInnov = fabsf(innov);
                float measR = KF_ULTRA_R;
                bool confirmedStep = false;

                if (absInnov > KF_ULTRA_JUMP_GATE_CM) {
                    // Nhay dot ngot > 6.0cm: bo qua xung nhieu 1 chu ky; neu 2 chu ky lien tiep dong thuan <= 3.0cm -> CHOT THANG SO THUC!
                    if (ultraJumpStreak[i] > 0 && fabsf(burstEstimateCm - ultraJumpCandCm[i]) <= KF_ULTRA_STEP_AGREE_CM) {
                        if (ultraJumpStreak[i] < 10) ultraJumpStreak[i]++;
                    } else {
                        ultraJumpCandCm[i] = burstEstimateCm;
                        ultraJumpStreak[i] = 1;
                    }
                    if (ultraJumpStreak[i] >= 2) {
                        confirmedStep = true;
                    } else {
                        measR = KF_ULTRA_SPIKE_R;
                    }
                } else {
                    ultraJumpStreak[i] = 0;
                }

                if (confirmedStep) {
                    // Chot thang ve khoang cach thuc vua xac nhan (het bi bo cham 4-5 giay!)
                    ultraKfX[i] = constrain(burstEstimateCm, 1.0f, 200.0f);
                    ultraKfP[i] = 0.65f;
                    ultraJumpStreak[i] = 0;
                    ultraDisplayCm[i] = roundf(ultraKfX[i] * 10.0f) / 10.0f;
                } else {
                    // Du bao & Cap nhat Kalman 1D: P = P + Q; K = P / (P + R); x = x + K*(z - x); P = (1 - K)*P
                    ultraKfP[i] += KF_ULTRA_Q;
                    const float K = ultraKfP[i] / (ultraKfP[i] + measR);
                    const float deltaX = constrain(K * innov, -KF_ULTRA_MAX_STEADY_STEP_CM, KF_ULTRA_MAX_STEADY_STEP_CM);
                    ultraKfX[i] = constrain(ultraKfX[i] + deltaX, 1.0f, 200.0f);
                    ultraKfP[i] = max(0.05f, (1.0f - K) * ultraKfP[i]);

                    // Tang 4: Deadband min 2 vung (0.20cm <= 16cm; 0.40cm > 16cm) + hien thi chuan 0.1cm
                    const float activeDeadband = (ultraKfX[i] <= ULTRASONIC_NEAR_ZONE_CM)
                        ? ULTRASONIC_NEAR_DEADBAND_CM
                        : ULTRASONIC_FAR_DEADBAND_CM;
                    if (fabsf(ultraKfX[i] - ultraDisplayCm[i]) >= activeDeadband) {
                        ultraDisplayCm[i] = roundf(ultraKfX[i] * 10.0f) / 10.0f;
                    }
                }
            }
            outStatus[i] = ULTRA_OK_DIST;
            outCm[i] = ultraDisplayCm[i];
        } else if (sawAnyAlive[i]) {
            // Cam bien van phat ECHO binh thuong (SONG 100%) nhung dang nhin ra khoang trong >200cm
            if (ultraHasState[i] && ++ultraMissCount[i] < ULTRASONIC_MISS_TOLERANCE) {
                outStatus[i] = ULTRA_OK_DIST;
                outCm[i] = ultraDisplayCm[i];
            } else {
                ultraHasState[i] = false;
                ultraMissCount[i] = 0;
                ultraJumpStreak[i] = 0;
                ultraLastRawCm[i] = 200.0f;
                outStatus[i] = ULTRA_OUT_OF_RANGE;
                outCm[i] = 200.0f;
            }
        } else {
            // Khong thay canh len ECHO nao trong ca 3 xung -> dut day / mat nguon 5V / sai chan TRIG / ket HIGH!
            ultraHasState[i] = false;
            ultraMissCount[i] = 0;
            ultraJumpStreak[i] = 0;
            ultraLastRawCm[i] = 200.0f;
            outStatus[i] = ULTRA_HW_FAULT;
            outCm[i] = 200.0f;
        }
        if (logTn2) {
            // TN2: t_ms, o, 3 xung hop le
            Serial.printf("TN2,%lu,%s,", scanMs, SLOT_IDS[i]);
            for (size_t k = 0; k < ULTRASONIC_BURST_SAMPLES; ++k) {
                if (k < cnt) Serial.print(samples[i][k], 3);
                Serial.print(',');
            }
            if (burstConsistent) {
                Serial.printf("%.3f,%.3f,%.1f,OK\n", burstEstimateCm, ultraKfX[i], outCm[i]);
            } else if (outStatus[i] == ULTRA_OK_DIST) {
                Serial.printf(",,%.1f,HELD\n", outCm[i]);
            } else {
                Serial.println(outStatus[i] == ULTRA_HW_FAULT ? ",,,FAULT" : ",,,NO_RANGE");
            }
        }
    }
}

// LOG P0 (21/12/2026): moi NGUON ngat moi in 1 lan -> biet chinh xac o nao, nhiet bao nhieu, RoR bao nhieu, vi sao ngat.
// Dong CSV de loc/ve bieu do:  P0TRIP,t_ms,nguon,o,T_C,RoR_Cps,gas_pct,gas_adc,dieu_kien
//                              P0SNAP,t_ms,A01=T/RoR,A02=...,relay,tripSources   (anh chup 4 o luc ngat)
//                              P0CLEAR,t_ms                                        (da reset, tripSources = 0)
static void printSlotTempRor(int i, String& tStr, String& rStr) {
    if (slotTempFault[i] || !slotLiveTempOk[i]) { tStr = "ERR"; rStr = ""; return; }
    if (tempProbeActive[i]) { tStr = String(temperatures[i], 1); rStr = String(tempRates[i], 2); return; }
    tStr = String(slotLiveTempC[i], 1); rStr = "";   // Dau do khong theo doi lien tuc -> khong co RoR
}

void logP0TripIfNew(unsigned long now) {
    if (tripSources == 0) {
        if (p0LoggedSources) Serial.printf("P0CLEAR,%lu\n", now);
        p0LoggedSources = 0;
        return;
    }
    const uint8_t fresh = (uint8_t)(tripSources & ~p0LoggedSources);
    if (!fresh) return;
    p0LoggedSources |= fresh;
    Serial.println("\n================ [P0] NGAT KHAN CAP - NGUYEN NHAN ================");
    Serial.println("P0TRIP,t_ms,nguon,o,T_C,RoR_Cps,gas_pct,gas_adc,dieu_kien");
    String tS, rS;
    if (fresh & TRIP_HEAT) {
        bool any = false;
        for (int i = 0; i < 4; i++) {
            if (!(heatTripRorMask & (1 << i))) continue;
            printSlotTempRor(i, tS, rS);
            Serial.printf("P0TRIP,%lu,ROR,%s,%s,%s,%d,%d,RoR>=%.2fC/s x2 lien tiep va T>=35C\n",
                          now, SLOT_IDS[i], tS.c_str(), rS.c_str(), gasPct, gasValue, (double)ROR_LIMIT);
            any = true;
        }
        for (int i = 0; i < 4; i++) {
            if (!(heatTripTempMask & (1 << i))) continue;
            printSlotTempRor(i, tS, rS);
            Serial.printf("P0TRIP,%lu,TEMP,%s,%s,%s,%d,%d,T>=%.0fC\n",
                          now, SLOT_IDS[i], tS.c_str(), rS.c_str(), gasPct, gasValue, (double)TEMP_DANGER_LIMIT);
            any = true;
        }
        if (!any) Serial.printf("P0TRIP,%lu,HEAT,-,%.1f,,%d,%d,nhiet (khong xac dinh duoc o)\n", now, (double)safetyMaxTempC, gasPct, gasValue);
    }
    if (fresh & TRIP_GAS)    Serial.printf("P0TRIP,%lu,GAS,-,%.1f,,%d,%d,ADC>=%d lien tuc %lums\n", now, (double)safetyMaxTempC, gasPct, gasValue, GAS_FIRE_LIMIT, (unsigned long)GAS_HOLD_MS);
    if (fresh & TRIP_MANUAL) Serial.printf("P0TRIP,%lu,MANUAL,-,%.1f,,%d,%d,lenh ngat khan tu Web/Serial\n", now, (double)safetyMaxTempC, gasPct, gasValue);
    if (fresh & TRIP_CAMERA) Serial.printf("P0TRIP,%lu,CAMERA,-,%.1f,,%d,%d,Camera AI bao chay/khoi\n", now, (double)safetyMaxTempC, gasPct, gasValue);
    Serial.printf("P0SNAP,%lu", now);
    for (int i = 0; i < 4; i++) {
        printSlotTempRor(i, tS, rS);
        Serial.printf(",%s=%s/%s", SLOT_IDS[i], tS.c_str(), rS.length() ? rS.c_str() : "-");
    }
    Serial.printf(",relay=%s,tripSources=%u\n", relayCurrentlyClosed ? "DONG" : "NGAT", (unsigned)tripSources);
    Serial.println("====================================================================");
}

