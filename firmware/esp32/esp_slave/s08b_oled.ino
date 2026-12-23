// 8B. HIEN THI MAN HINH OLED 128x64 I2C (SSD1306/SSD1315/SH1106 — D21/D32)
#if ENABLE_OLED_SH1106
bool oledSendRawCmdBlock(const uint8_t* bytes, size_t count);

constexpr uint32_t OLED_REFRESH_MS = 60000UL;   // Gui lai chuoi khoi tao OLED moi 60 s (man tu tat do sut ap se tu sang lai)
uint32_t oledSoftReinitCount = 0;
bool     oledQrDimmed = false;   // Dang hien QR -> do sang 40 (chong loe); khoi tao lai mem phai giu nguyen

// Khoi tao lai MEM: gui lai chuoi init cua U8g2 nhung KHONG xoa RAM man hinh (khong nhay trang), bat lai man + bom dien ap.
// Dung khi OLED co the da tu reset do sut ap nhung van tra ACK I2C. Tra ve false neu mat ACK -> de khoi phuc day du.
bool oledSoftReinit() {
    if (!oledReady || activeOled == nullptr) return false;
    Wire.beginTransmission(oledI2cAddr);
    if (Wire.endTransmission() != 0) { oledReady = false; return false; }
    activeOled->initDisplay();
    activeOled->setDisplayRotation(oledMirrorH ? U8G2_MIRROR : (oledFlipped180 ? U8G2_R2 : U8G2_R0));
    activeOled->setPowerSave(0);
    activeOled->setContrast(oledQrDimmed ? 40 : 255);
    if (!oledUseSh1106) {
        const uint8_t wakeSeq[] = {0x8D, 0x14, 0xA4, 0xA6, 0xAF};
        oledSendRawCmdBlock(wakeSeq, sizeof(wakeSeq));
    }
    oledSoftReinitCount++;
    return true;
}

bool initOledDisplay() {
    // Ha toc do I2C xuong 100kHz de chong treo bus tren day breadboard!
    Wire.end();
    delay(5);
    Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL, 100000);
    Wire.setClock(100000);
    Wire.setTimeOut(50);

    // Tu dong do dia chi I2C pho bien cua OLED (0x3C hoac 0x3D) de chong treo bus khi thao man hinh
    const uint8_t addrs[2] = {0x3C, 0x3D};
    oledReady = false;
    for (int i = 0; i < 2; i++) {
        Wire.beginTransmission(addrs[i]);
        if (Wire.endTransmission() == 0) {
            oledI2cAddr = addrs[i];
            oledReady = true;
            break;
        }
    }
    if (!oledReady) {
        Serial.println("[OLED] CANH BAO: Khong thay man hinh OLED tai 0x3C/0x3D (kiem tra VCC=3V3, GND, SCL=D32, SDA=D21).");
        return false;
    }

    activeOled = oledUseSh1106 ? static_cast<U8G2*>(&oledSh1106) : static_cast<U8G2*>(&oledSsd1306);
    // Phai setBusClock(100000) & setI2CAddress TRUOC begin() de chuoi khoi tao chay dung 100kHz (tranh loi 400kHz)!
    Wire.end();
    delay(5);
    activeOled->setBusClock(100000);
    activeOled->setI2CAddress((uint8_t)(oledI2cAddr << 1));
    activeOled->begin();
    Wire.setClock(100000);
    Wire.setTimeOut(50);
    activeOled->setDisplayRotation(oledMirrorH ? U8G2_MIRROR : (oledFlipped180 ? U8G2_R2 : U8G2_R0));
    activeOled->setPowerSave(0);
    activeOled->setContrast(255);

    // Kich hoat ro bom dien ap noi (0x8D 0x14) cho SSD1306/SSD1315 de dam bao sang 100% ngay khi bat nguon
    if (!oledUseSh1106) {
        const uint8_t wakeSeq[] = {0x8D, 0x14, 0xA4, 0xA6, 0xAF};
        oledSendRawCmdBlock(wakeSeq, sizeof(wakeSeq));
    }

    Serial.printf("[OLED] %s I2C 100kHz san sang @ 0x%02X (SDA=D%d, SCL=D%d, xoay=%s, VCC=3V3).\n",
        oledUseSh1106 ? "SH1106 1.3\"" : "SSD1306/1315 0.96\"",
        oledI2cAddr, PIN_OLED_SDA, PIN_OLED_SCL, oledFlipped180 ? "180" : "0");
    return true;
}

void diagnoseOledI2cBus() {
    Serial.println("\n================ [CHAN DOAN BUS I2C MAN HINH OLED] ================");
    Wire.end();
    delay(10);

    // 1. Do dien ap tinh voi tro keo xuong (INPUT_PULLDOWN ~45k):
    //    OLED 1.3" co tro keo len 4.7k-10k noi len VCC -> neu co nguon 3.3V & day thong se DOC = 1
    //    Neu DOC = 0 (LOW) -> dut day / long chan / mat nguon VCC 3.3V cua OLED!
    pinMode(PIN_OLED_SDA, INPUT_PULLDOWN);
    pinMode(PIN_OLED_SCL, INPUT_PULLDOWN);
    delay(5);
    int sdaPd = digitalRead(PIN_OLED_SDA);
    int sclPd = digitalRead(PIN_OLED_SCL);

    // 2. Do dien ap tinh voi tro keo len (INPUT_PULLUP ~45k):
    //    Neu DOC = 0 (LOW) -> chan dang bi chap GND hoac cam nguoc VCC/GND!
    pinMode(PIN_OLED_SDA, INPUT_PULLUP);
    pinMode(PIN_OLED_SCL, INPUT_PULLUP);
    delay(5);
    int sdaPu = digitalRead(PIN_OLED_SDA);
    int sclPu = digitalRead(PIN_OLED_SCL);

    Serial.printf("[I2C PIN] SDA(D%d): PullDown=%d PullUp=%d | SCL(D%d): PullDown=%d PullUp=%d\n",
                  PIN_OLED_SDA, sdaPd, sdaPu, PIN_OLED_SCL, sclPd, sclPu);

    if (sdaPu == 0 || sclPu == 0) {
        Serial.println("[I2C KET LUAN] BI KE0 THAP (CHAP GND / NGUOC NGUON VCC-GND) tren chan co PullUp=0!");
    } else if (sdaPd == 0 && sclPd == 0) {
        Serial.println("[I2C KET LUAN] KHONG CO TRO KEO LEN TU OLED -> Mat nguon 3.3V hoac long/dut day SDA+SCL!");
    } else if (sdaPd == 0 || sclPd == 0) {
        Serial.printf("[I2C KET LUAN] LONG/DUT 1 DAY: %s dang ho mach (PullDown=0)!\n",
                      sdaPd == 0 ? "SDA(D21)" : "SCL(D32)");
    } else {
        Serial.println("[I2C KET LUAN] Dien ap keo len 3.3V tren ca SDA(D21) & SCL(D32) DEU TOT (OLED da co nguon!).");
    }

    auto scanPair = [](uint8_t sdaPin, uint8_t sclPin, uint32_t freqHz, const char* label) -> int {
        Wire.end();
        delay(5);
        Wire.begin(sdaPin, sclPin, freqHz);
        Wire.setClock(freqHz);
        Wire.setTimeOut(40);
        int found = 0;
        Serial.printf("[I2C SCAN] %s (SDA=D%d, SCL=D%d @ %lukHz): ", label, sdaPin, sclPin, (unsigned long)(freqHz / 1000UL));
        for (uint8_t a = 0x08; a <= 0x77; a++) {
            Wire.beginTransmission(a);
            if (Wire.endTransmission() == 0) {
                Serial.printf("0x%02X ", a);
                found++;
            }
        }
        if (found == 0) Serial.println("KHONG THAY THIET BI");
        else            Serial.printf("(Tong %d thiet bi)\n", found);
        return found;
    };

    int nNormal = scanPair(PIN_OLED_SDA, PIN_OLED_SCL, 50000, "Chuan");
    int nSwapped = 0;
    if (nNormal == 0) {
        nSwapped = scanPair(PIN_OLED_SCL, PIN_OLED_SDA, 50000, "Thu DAO DAY SDA<->SCL");
        if (nSwapped > 0) {
            Serial.println("[I2C KET LUAN] PHAT HIEN DANG CAM NGUOC 2 DAY SDA <-> SCL! Doi lai D21=SDA, D32=SCL.");
        }
    }
    // Khoi phuc lai bus I2C chuan (SDA=D21, SCL=D32)
    if (nNormal > 0) {
        initOledDisplay();
        if (oledReady) renderOledStatus();
    } else {
        Wire.end();
        Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL, 100000);
        Wire.setClock(100000);
        Wire.setTimeOut(50);
    }
    Serial.println("===================================================================\n");
}

bool oledSendRawCmdBlock(const uint8_t* bytes, size_t count) {
    if (!oledReady) return false;
    Wire.beginTransmission(oledI2cAddr);
    Wire.write(0x00);
    Wire.write(bytes, count);
    return Wire.endTransmission() == 0;
}

void runOledDiagnosticProfile(char profile) {
    if (!oledReady && !initOledDisplay()) {
        Serial.println("[OLED TEST] Chua tim thay man hinh I2C (0x3C/0x3D).");
        return;
    }
    bool ok = false;
    if (profile == 'a') {
        const uint8_t seq[] = {
            0xae, 0xd5, 0x80, 0xa8, 63, 0xd3, 0, 0x40,
            0xad, 0x8b, 0x32,
            0xa1, 0xc8, 0xda, 0x12, 0x81, 0xff, 0xd9, 0x1f, 0xdb, 0x40, 0xa5, 0xa6, 0xaf
        };
        ok = oledSendRawCmdBlock(seq, sizeof(seq));
        Serial.println(ok ? "[OLED TEST] SH1106 (a): OK - man phai sang trang 100%" : "[OLED TEST] SH1106 (a): LOI I2C");
    } else if (profile == 'b') {
        const uint8_t seq[] = {
            0xae, 0xd5, 0x80, 0xa8, 63, 0xd3, 0, 0x40,
            0x8d, 0x14, 0x20, 0x02,
            0xa1, 0xc8, 0xda, 0x12, 0x81, 0xff, 0xd9, 0xf1, 0xdb, 0x40, 0xa5, 0xa6, 0xaf
        };
        ok = oledSendRawCmdBlock(seq, sizeof(seq));
        Serial.println(ok ? "[OLED TEST] SSD1306 (b): OK - man phai sang trang 100%" : "[OLED TEST] SSD1306 (b): LOI I2C");
    } else if (profile == 'd') {
        const uint8_t seq[] = {
            0xae, 0xd5, 0x80, 0xa8, 63, 0xd3, 0, 0x40,
            0x8d, 0x14, 0xad, 0x30, 0x20, 0x02,
            0xa1, 0xc8, 0xda, 0x12, 0x81, 0xff, 0xd9, 0x22, 0xdb, 0x20, 0xa5, 0xa6, 0xaf
        };
        ok = oledSendRawCmdBlock(seq, sizeof(seq));
        Serial.println(ok ? "[OLED TEST] SSD1315 (d): OK - man phai sang trang 100%" : "[OLED TEST] SSD1315 (d): LOI I2C");
    } else if (profile == 'e') {
        const uint8_t resume[] = {0xa4, 0xa6, 0xaf};
        ok = oledSendRawCmdBlock(resume, sizeof(resume));
        Serial.println(ok ? "[OLED TEST] (e): Da quay ve hien thi SEPCS binh thuong" : "[OLED TEST] (e): LOI I2C");
    }
}

void showOledBootSplash(const char* sub1, const char* sub2) {
    if (!oledReady || !activeOled) return;
    U8G2& oled = *activeOled;
    oled.clearBuffer();
    oled.drawBox(0, 0, 128, 15);
    oled.setDrawColor(0);
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(14, 11, "SEPCS EV SAFETY");
    oled.setDrawColor(1);
    oled.setFont(u8g2_font_6x10_tr);
    oled.drawStr(4, 32, sub1 ? sub1 : "");
    oled.drawStr(4, 48, sub2 ? sub2 : "");
    oled.drawFrame(0, 0, 128, 64);
    oled.sendBuffer();
}

// Danh sach o do lech dang "A1,A2,A3"
void formatMisalignedSlotsLabel(uint8_t mask, char* out, size_t cap) {
    if (cap == 0) return;
    out[0] = '\0';
    for (int i = 0; i < 4; i++) {
        if ((mask & (1u << i)) == 0) continue;
        char tok[5];
        snprintf(tok, sizeof(tok), "%sA%d", out[0] ? "," : "", i + 1);
        strncat(out, tok, cap - strlen(out) - 1);
    }
}

void buildWebPortalUrl(char* out, size_t cap) {
    if (webPortalUrlOverride[0] != '\0') {
        snprintf(out, cap, "%s", webPortalUrlOverride);
        return;
    }
    IPAddress webIp(0, 0, 0, 0);
    #if ENABLE_LAN_EDGE_SYNC
    if (camEdgeIp != IPAddress(0, 0, 0, 0)) webIp = camEdgeIp;
    else if (lastHubLanIp != IPAddress(0, 0, 0, 0)) webIp = lastHubLanIp;
    #endif
    if (webIp != IPAddress(0, 0, 0, 0)) {
        snprintf(out, cap, "http://%u.%u.%u.%u:3001/?m=1",
                 (unsigned)webIp[0], (unsigned)webIp[1], (unsigned)webIp[2], (unsigned)webIp[3]);
    } else {
        snprintf(out, cap, "http://192.168.1.224:3001/?m=1");
    }
}

static int s_cachedQrSize = 0;
static uint8_t s_cachedQrBits[128];

static void onEsp32QrGenerated(esp_qrcode_handle_t qr) {
    const int sz = esp_qrcode_get_size(qr);
    if (sz <= 0 || sz > 29) {
        s_cachedQrSize = 0;
        return;
    }
    memset(s_cachedQrBits, 0, sizeof(s_cachedQrBits));
    for (int y = 0; y < sz; y++) {
        for (int x = 0; x < sz; x++) {
            if (esp_qrcode_get_module(qr, x, y)) {
                const int bit = y * sz + x;
                s_cachedQrBits[bit >> 3] |= (uint8_t)(1u << (bit & 7));
            }
        }
    }
    s_cachedQrSize = sz;
}

static void renderOledMisalignedQr(uint8_t mask) {
    if (!oledReady || !activeOled) return;
    U8G2& oled = *activeOled;
    static char cachedUrl[64] = "";

    char url[64];
    buildWebPortalUrl(url, sizeof(url));
    if (strlen(url) > 53) url[53] = '\0';
    if (s_cachedQrSize == 0 || strcmp(cachedUrl, url) != 0) {
        s_cachedQrSize = 0;
        esp_qrcode_config_t cfg = {
            .display_func = onEsp32QrGenerated,
            .max_qrcode_version = 3,
            .qrcode_ecc_level = ESP_QRCODE_ECC_LOW,
        };
        if (esp_qrcode_generate(&cfg, url) == ESP_OK && s_cachedQrSize > 0) {
            snprintf(cachedUrl, sizeof(cachedUrl), "%s", url);
            Serial.printf("[QR] Ma QR tren OLED: %s (%dx%d module)\n", url, s_cachedQrSize, s_cachedQrSize);
        }
    }

    if (s_cachedQrSize > 0) {
        // Vung trang (quiet zone) phu tron o 64x64 ben trai: QR v2 (25 module x 2px) con 7px = 3.5 module moi canh.
        // Ban cu gioi han pad 4px (2 module) -> nhieu dien thoai khong nhan dien duoc.
        const int scale = (s_cachedQrSize * 2 <= 60) ? 2 : 1;
        const int qrPx = s_cachedQrSize * scale;
        const int off = (64 - qrPx) / 2;
        oled.setDrawColor(1);
        oled.drawBox(0, 0, 64, 64);
        oled.setDrawColor(0);
        for (int qy = 0; qy < s_cachedQrSize; qy++) {
            for (int qx = 0; qx < s_cachedQrSize; qx++) {
                const int bit = qy * s_cachedQrSize + qx;
                if ((s_cachedQrBits[bit >> 3] & (1u << (bit & 7))) != 0) {
                    oled.drawBox(off + qx * scale, off + qy * scale, scale, scale);
                }
            }
        }
        oled.setDrawColor(1);
    }

    // Ben phai (x 65..127): "Car in slot" / "A1,A2" / [MISALIGNED] / "Scan QR" "for detail" / dia chi web
    char slotLbl[20];
    formatMisalignedSlotsLabel(mask, slotLbl, sizeof(slotLbl));
    oled.setFont(u8g2_font_5x8_tr);
    oled.drawStr(67, 8, "Car in slot");
    oled.setFont(strlen(slotLbl) <= 9 ? u8g2_font_6x10_tr : u8g2_font_5x8_tr);
    oled.drawStr(67, 20, slotLbl);

    oled.drawBox(65, 23, 63, 12);
    oled.setDrawColor(0);
    oled.setFont(u8g2_font_6x10_tr);
    oled.drawStr(66, 33, "MISALIGNED");
    oled.setDrawColor(1);
    oled.setFont(u8g2_font_5x8_tr);
    oled.drawStr(67, 43, "Scan QR");
    oled.drawStr(67, 51, "for detail");

    // Dia chi Web nho phia duoi de go tay neu khong quet duoc
    char host[24] = "";
    char tail[24] = "";
    const char* h = strstr(url, "://");
    h = h ? h + 3 : url;
    size_t hl = strcspn(h, ":/");
    if (hl >= sizeof(host)) hl = sizeof(host) - 1;
    memcpy(host, h, hl);
    host[hl] = '\0';
    snprintf(tail, sizeof(tail), "%s", h + hl);
    oled.setFont(u8g2_font_4x6_tr);
    oled.drawStr(66, 57, host);
    oled.drawStr(66, 63, tail);
    oled.sendBuffer();
}

void renderOledStatus() {
    if (!oledReady || !activeOled) return;
    U8G2& oled = *activeOled;
    oled.clearBuffer();

    // MAN HINH CANH BAO KHAN CAP P0 (DAO MAU NHAP NHAY DE NHIN RO TU XA)
    if (isEmergency) {
        const bool blink = ((millis() / 500UL) % 2UL) == 0;
        if (blink) {
            oled.drawBox(0, 0, 128, 16);
            oled.setDrawColor(0);
        } else {
            oled.drawFrame(0, 0, 128, 16);
            oled.setDrawColor(1);
        }
        oled.setFont(u8g2_font_6x12_tf);
        oled.drawStr(8, 12, "!! CANH BAO PCCC !!");
        oled.setDrawColor(1);

        oled.setFont(u8g2_font_6x10_tr);
        oled.drawStr(1, 29, "NGAT RELAY - MO BARIE");

        char envLine[28];
        float eSum = 0.0f; int eN = 0;   // TB = nhiet do trung binh cac dau do dang song
        for (int i = 0; i < 4; i++) {
            if (tempProbeActive[i] && !slotTempFault[i]) { eSum += temperatures[i]; eN++; }
            else if (slotLiveTempOk[i] && !slotTempFault[i]) { eSum += slotLiveTempC[i]; eN++; }
        }
        if (eN > 0) {
            snprintf(envLine, sizeof(envLine), "TB:%.1fC G:%d%% Q:100%%", eSum / eN, gasPct);
        } else {
            snprintf(envLine, sizeof(envLine), "TB:--.-C G:%d%% Q:100%%", gasPct);
        }
        oled.drawStr(1, 43, envLine);
        oled.drawHLine(0, 48, 128);
        oled.drawStr(1, 60, safeForResetNow ? "COI:ON | SAN SANG RST" : "COI:ON | CHO AN TOAN");
        oled.sendBuffer();
        return;
    }

    // MAN HINH QR KHI CO XE DO LECH / CHEO
    // Chu ky: QR + thong bao 10s -> man hinh thuong 5s -> lap lai cho toi khi het do lech.
    uint8_t misalignedMask = 0;
    for (int i = 0; i < 4; i++) {
        if (isSlotAlignBlocked(i)) misalignedMask |= (uint8_t)(1u << i);
    }
    static unsigned long qrCycleStartMs = 0;
    static uint8_t qrPrevMask = 0;
    const unsigned long qrNow = millis();
    if (misalignedMask == 0) {
        qrCycleStartMs = 0;
    } else if (qrCycleStartMs == 0 || (misalignedMask & (uint8_t)~qrPrevMask) != 0) {
        qrCycleStartMs = qrNow;   // Co o moi bi lech -> hien QR ngay tu dau chu ky
    }
    qrPrevMask = misalignedMask;
    const bool showQr = (misalignedMask != 0) &&
                        ((qrNow - qrCycleStartMs) % (QR_SHOW_MS + QR_HIDE_MS)) < QR_SHOW_MS;
    // Giam do sang khi hien QR: OLED sang 255 bi loe (bloom) lam lap cac module 2px -> camera khong doc duoc.
    if (showQr != oledQrDimmed) {
        oledQrDimmed = showQr;
        oled.setContrast(oledQrDimmed ? 40 : 255);
    }
    if (showQr) {
        renderOledMisalignedQr(misalignedMask);
        return;
    }

    // MAN HINH VAN HANH CHUAN (P1 -> P5): HEADER + 4 O DO TRUC QUAN + CAM BIEN + CO CAU
    // 1. Thanh tieu de dao mau (y = 0..11)
    oled.drawBox(0, 0, 128, 12);
    oled.setDrawColor(0);
    oled.setFont(u8g2_font_6x10_tr);

    #if ENABLE_LAN_EDGE_SYNC
    const bool edgeActive = (camEdgePort > 0 && (millis() - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS);
    #else
    const bool edgeActive = false;
    #endif
    #if ENABLE_EMQX_MQTT
    const char* netBadge = edgeActive ? "EDGE" : (mqtt.connected() ? "MQTT" : (WiFi.status() == WL_CONNECTED ? "WIFI" : "LOC "));
    #else
    extern bool espNowPeerPaired;
    const char* netBadge = edgeActive ? "EDGE" : (espNowPeerPaired ? "NOW " : (WiFi.status() == WL_CONNECTED ? "WIFI" : "LOC "));
    #endif

    char hdr[26];
    snprintf(hdr, sizeof(hdr), "SEPCS %s  %d/4 %s", activePriorityLevel.c_str(), parkedCount, netBadge);
    oled.drawStr(2, 9, hdr);
    oled.setDrawColor(1);

    // 2. 4 o do xe truc quan [A1] [A2] [A3] [A4] (y = 14..37)
    for (int i = 0; i < 4; i++) {
        const int bx = 1 + (oledReverseSlots ? (3 - i) : i) * 32;
        const int by = 14;
        const int bw = 30;
        const int bh = 23;
        const bool isChg = isSlotActivelyCharging(i);

        if (isChg) {
            oled.drawBox(bx, by, bw, bh);
            oled.setDrawColor(0);
        } else {
            oled.drawFrame(bx, by, bw, bh);
            oled.setDrawColor(1);
        }

        char idStr[4];
        snprintf(idStr, sizeof(idStr), "A%d", i + 1);
        oled.drawStr(bx + 9, by + 9, idStr);

        char stStr[6];
        if (slotTempFault[i]) {
            snprintf(stStr, sizeof(stStr), "ERR");
        } else if (isSlotAlignBlocked(i)) {
            snprintf(stStr, sizeof(stStr), "LCH");
        } else if (slotPlugLockStartMs[i] > 0 && !slotApprovedForCharge[i]) {
            const unsigned long el = millis() - slotPlugLockStartMs[i];
            snprintf(stStr, sizeof(stStr), "%lus", (unsigned long)((PLUG_LOCK_MS - min((unsigned long)PLUG_LOCK_MS, el) + 999UL) / 1000UL));
        } else if (slotChargeFull[i] && isOccupied[i]) {
            snprintf(stStr, sizeof(stStr), "DAY");
        } else if (isChg) {
            snprintf(stStr, sizeof(stStr), "%u%%", (unsigned)constrain((int)roundf(slotSocPct[i]), 0, 99));
        } else if (isOccupied[i]) {
            snprintf(stStr, sizeof(stStr), "XE");
        } else if (parkHoldStartMs[i] > 0) {
            snprintf(stStr, sizeof(stStr), "%us", (unsigned)parkConfirmSec[i]);
        } else {
            snprintf(stStr, sizeof(stStr), "---");
        }
        const int txtW = (int)strlen(stStr) * 6;
        oled.drawStr(bx + max(1, (bw - txtW) / 2), by + 20, stStr);
        oled.setDrawColor(1);
    }

    // 3. Nhiet do trung binh 4 o DS18B20, khi gas MQ-2, quat D4 (y = 49)
    float sumTempC = 0.0f;
    int validTempCount = 0;
    for (int i = 0; i < 4; i++) {
        if (tempProbeActive[i] && !slotTempFault[i]) {
            sumTempC += temperatures[i];
            validTempCount++;
        } else if (slotLiveTempOk[i] && !slotTempFault[i]) {
            sumTempC += slotLiveTempC[i];
            validTempCount++;
        }
    }
    char envLine[28];
    if (validTempCount > 0) {
        snprintf(envLine, sizeof(envLine), "TB:%4.1fC G:%2d%% Q:%3d%%", sumTempC / (float)validTempCount, gasPct, effectiveFanPct);
    } else {
        snprintf(envLine, sizeof(envLine), "TB:--.-C G:%2d%% Q:%3d%%", gasPct, effectiveFanPct);
    }
    oled.drawStr(2, 49, envLine);
    oled.drawHLine(0, 52, 128);

    // 4. Trang thai Relay D22, Barie D13, Camera AI (y = 63)
    const char* relTxt = relayCurrentlyClosed ? "ON " : "OFF";
    const char* barTxt = manualBarrierOpen ? "MO" : "DG";
    const char* camTxt = camLinkOnline ? "ON " : "OFF";   // Chi bao CAM:ON/OFF, khong hien thong bao camera che/mat
    char botLine[28];
    snprintf(botLine, sizeof(botLine), "R:%s B:%s CAM:%s", relTxt, barTxt, camTxt);
    oled.drawStr(2, 63, botLine);

    oled.sendBuffer();
}
#endif

