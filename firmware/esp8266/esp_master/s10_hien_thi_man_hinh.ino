// 10. HIEN THI MAN HINH I2C (LOADING 0..100% -> KET NOI THANH CONG -> 0/4 XE)
static void updateLoadingProgress() {
    uint8_t target = 15;
    if (espNowLocked) {
        target = 100;
    } else if (everConnected) {
        // Mat tin hieu: dao dong tu 15% den 85% trong luc cho ket noi lai ESP32
        const uint8_t osc = (uint8_t)((millis() / 90UL) % 70UL);
        target = (uint8_t)(15 + osc);
        loadingPctDisplay = target;
        return;
    } else if (WiFi.status() == WL_CONNECTED) {
        target = mqtt.connected() ? 88 : 74;
    } else if (wifiConnectingNow) {
        target = 52;
    } else {
        target = 25;
    }
    loadingPctTarget = target;
    if (loadingPctDisplay < loadingPctTarget) {
        uint8_t step = (target == 100) ? 8 : 3;
        loadingPctDisplay = (uint8_t)min<int>(loadingPctTarget, (int)loadingPctDisplay + (int)step);
    } else if (loadingPctDisplay > loadingPctTarget) {
        loadingPctDisplay = loadingPctTarget;
    }
}

static void renderOledPixelLoading(uint8_t pct, bool lostSignal) {
    U8G2& u = *activeOled;
    const uint8_t clampedPct = min<uint8_t>(100, pct);
    const char* topTxt = lostSignal ? "RECONNECT" : "LOADING";
    char pctTxt[8];
    snprintf(pctTxt, sizeof(pctTxt), "%u%%", (unsigned)clampedPct);

    // Khung thanh loading kieu pixel-art (vien day 2px, bo goc bac thang y het anh mau!)
    const int bx = 10, by = 24, bw = 108, bh = 16;
    const int innerMaxW = bw - 8; // 100 px -> 1% = dung 1 px!
    const int fillW = (innerMaxW * (int)clampedPct) / 100;

    u.firstPage();
    do {
        // 1. Chu LOADING lon dam o phia tren (can giua)
        u.setFont(u8g2_font_profont17_tr);
        int tw = u.getStrWidth(topTxt);
        u.drawStr(max(2, (128 - tw) / 2), 17, topTxt);

        // 2. Vien khung pixel-art 2px co goc cat bac thang (khong tron)
        u.drawBox(bx + 2, by,          bw - 4, 2);      // Canh tren 2px
        u.drawBox(bx + 2, by + bh - 2, bw - 4, 2);      // Canh duoi 2px
        u.drawBox(bx,     by + 2,      2,      bh - 4); // Canh trai 2px
        u.drawBox(bx + bw - 2, by + 2, 2,      bh - 4); // Canh phai 2px

        // Ruot thanh tien trinh ben trong (chua khoang trang 2px xung quanh)
        if (fillW > 0) {
            u.drawBox(bx + 4, by + 4, fillW, bh - 8);
        }

        // 3. Phan tram lon dam o phia duoi (0% .. 100%, can giua)
        u.setFont(u8g2_font_fub14_tr);
        int pw = u.getStrWidth(pctTxt);
        u.drawStr(max(2, (128 - pw) / 2), 60, pctTxt);
    } while (u.nextPage());
}

static void renderOledBootConnecting() {
    updateLoadingProgress();
    renderOledPixelLoading(loadingPctDisplay, everConnected);
}

static void renderOledConnectedSplash() {
    U8G2& u = *activeOled;
    char l2[30];
    snprintf(l2, sizeof(l2), "ESP32:OK | CH:%02u | %s",
             (unsigned)currentChannel, mqtt.connected() ? "WEB:OK" : "ESP-NOW");
    const char* okTxt = "KET NOI THANH CONG";

    u.firstPage();
    do {
        u.drawBox(0, 0, 128, 12);
        u.setDrawColor(0);
        u.setFont(u8g2_font_6x10_tr);
        u.drawStr(28, 9, "SEPCS MASTER");
        u.setDrawColor(1);

        u.drawRFrame(2, 15, 124, 47, 4);

        // Bieu tuong vong tron + dau tich thanh cong
        u.drawCircle(64, 28, 9, U8G2_DRAW_ALL);
        u.drawLine(59, 28, 62, 31);
        u.drawLine(62, 31, 69, 24);
        u.drawLine(59, 29, 62, 32);
        u.drawLine(62, 32, 69, 25);

        // Dong chu KET NOI THANH CONG
        u.setFont(u8g2_font_6x10_tr);
        int ow = u.getStrWidth(okTxt);
        u.drawStr(max(4, (128 - ow) / 2), 49, okTxt);

        // Trang thai kenh & Web
        u.setFont(u8g2_font_5x8_tr);
        int sw = u.getStrWidth(l2);
        u.drawStr(max(4, (128 - sw) / 2), 59, l2);
    } while (u.nextPage());
}

static void renderOledEmergency() {
    const SepcsEspNowStatus& st = liveStatus;
    U8G2& u = *activeOled;
    const bool blink = ((millis() / 450UL) % 2UL) == 0;
    char envLine[28];
    // TB = nhiet do TRUNG BINH cac dau do DS18B20 dang song (bo qua o loi nhiet)
    float sumT = 0.0f; int nT = 0;
    for (int i = 0; i < 4; i++) {
        const bool tOk = ((st.slots[i].flags & (1 << 4)) != 0) && ((st.slots[i].flags & (1 << 3)) == 0);
        if (tOk && st.slots[i].tempX10 > -500) { sumT += st.slots[i].tempX10 / 10.0f; nT++; }
    }
    if (nT > 0) {
        snprintf(envLine, sizeof(envLine), "TB:%4.1fC G:%2u%% Q:%3u%%",
                 sumT / nT, (unsigned)st.gasPct, (unsigned)st.fanPct);
    } else {
        snprintf(envLine, sizeof(envLine), "TB:--.-C G:%2u%% Q:%3u%%",
                 (unsigned)st.gasPct, (unsigned)st.fanPct);
    }
    const bool safeReset = (st.systemFlags & (1 << 1)) != 0;

    u.firstPage();
    do {
        if (blink) {
            u.drawBox(0, 0, 128, 16);
            u.setDrawColor(0);
        } else {
            u.drawFrame(0, 0, 128, 16);
            u.setDrawColor(1);
        }
        u.setFont(u8g2_font_6x12_tf);
        u.drawStr(8, 12, "!! CANH BAO PCCC !!");
        u.setDrawColor(1);
        u.setFont(u8g2_font_6x10_tr);
        u.drawStr(2, 30, "NGAT RELAY - MO BARIE");
        u.drawStr(2, 44, envLine);
        u.drawHLine(0, 49, 128);
        u.drawStr(2, 61, safeReset ? "COI:ON | SAN SANG RST" : "COI:ON | CHO AN TOAN");
    } while (u.nextPage());
}

static void renderOledMisalignedQr(uint8_t mask) {
    static char cachedUrl[64] = "";
    static uint8_t cachedQrBuf[160];
    static QRCode cachedQr;
    static bool cachedOk = false;

    const SepcsEspNowStatus& st = liveStatus;
    char url[64];
    if (st.webIpOctets[0] != 0) {
        snprintf(url, sizeof(url), "http://%u.%u.%u.%u:3001/?m=1",
                 (unsigned)st.webIpOctets[0], (unsigned)st.webIpOctets[1],
                 (unsigned)st.webIpOctets[2], (unsigned)st.webIpOctets[3]);
    } else {
        snprintf(url, sizeof(url), "http://192.168.1.224:3001/?m=1");
    }
    if (!cachedOk || strcmp(cachedUrl, url) != 0) {
        const size_t ulen = strlen(url);
        const uint8_t ver = (ulen <= 17) ? 1 : ((ulen <= 32) ? 2 : 3);
        cachedOk = (qrcode_initText(&cachedQr, cachedQrBuf, ver, ECC_LOW, url) == 0);
        snprintf(cachedUrl, sizeof(cachedUrl), "%s", url);
    }

    char list[24] = "";
    uint8_t total = 0;
    for (int i = 0; i < 4; i++) if (mask & (1u << i)) total++;
    uint8_t cnt = 0;
    for (int i = 0; i < 4; i++) {
        if ((mask & (1u << i)) == 0) continue;
        if (cnt > 0) strncat(list, (total == 2) ? ", " : ",", sizeof(list) - strlen(list) - 1);
        char tok[4];
        snprintf(tok, sizeof(tok), "A%d", i + 1);
        strncat(list, tok, sizeof(list) - strlen(list) - 1);
        cnt++;
    }
    char slotLbl[20];
    if (total <= 2) snprintf(slotLbl, sizeof(slotLbl), "O %s", list);
    else            snprintf(slotLbl, sizeof(slotLbl), "%s", list);

    U8G2& u = *activeOled;
    u.firstPage();
    do {
        if (cachedOk) {
            // Quiet zone phu tron o 64x64 ben trai (v2: 3.5 module moi canh thay vi 2 module).
            const int scale = (cachedQr.size * 2 <= 60) ? 2 : 1;
            const int qrPx = cachedQr.size * scale;
            const int off = (64 - qrPx) / 2;
            u.setDrawColor(1);
            u.drawBox(0, 0, 64, 64);
            u.setDrawColor(0);
            for (uint8_t qy = 0; qy < cachedQr.size; qy++) {
                for (uint8_t qx = 0; qx < cachedQr.size; qx++) {
                    if (qrcode_getModule(&cachedQr, qx, qy)) {
                        u.drawBox(off + qx * scale, off + qy * scale, scale, scale);
                    }
                }
            }
            u.setDrawColor(1);
        }
        u.drawBox(65, 0, 63, 11);
        u.setDrawColor(0);
        u.setFont(u8g2_font_6x10_tr);
        u.drawStr(73, 9, "DO LECH!");
        u.setDrawColor(1);
        u.setFont(strlen(slotLbl) <= 10 ? u8g2_font_6x10_tr : u8g2_font_5x8_tr);
        u.drawStr(66, 22, slotLbl);
        u.setFont(u8g2_font_5x8_tr);
        u.drawStr(66, 33, "Vui long mo");
        u.drawStr(66, 42, "duong link");
        u.drawStr(66, 51, "QR ben trai");
        u.drawStr(66, 60, "de xac nhan");
    } while (u.nextPage());
}

// So xe trong bai: o co xe hoac xe dang do lech deu tinh
static uint8_t countParkedSlots() {
    const SepcsEspNowStatus& st = liveStatus;
    uint8_t n = 0;
    for (int i = 0; i < 4; i++) {
        if ((st.slots[i].flags & ((1 << 0) | (1 << 2))) != 0) n++;
    }
    return min<uint8_t>(4, max<uint8_t>(n, st.parkedCount));
}

// O bi KHOA (giong isSlotLocked cua ESP32): loi nhiet, hoac HC-SR04 loi khi mat / bi che Camera
static bool isSlotLockedMaster(int i) {
    const SepcsEspNowStatus& st = liveStatus;
    const bool camOn  = (st.systemFlags & (1 << 5)) != 0;
    const bool camOcc = (st.systemFlags & (1 << 6)) != 0;
    const uint8_t f = st.slots[i].flags;
    const bool tempFault = (f & (1 << 3)) != 0;
    const bool ultraOk   = (f & (1 << 5)) != 0;
    return tempFault || (!ultraOk && (!camOn || camOcc));
}

// Man hinh ngoai cong (chot 21/12): FREE n/4 hoac FULL, cung cong thuc voi barie:
// FREE = 4 - so xe do - so o KHOA dang trong (o khoa co xe da nam trong so xe)
static void renderOledSimpleCount() {
    const SepcsEspNowStatus& st = liveStatus;
    U8G2& u = *activeOled;
    const uint8_t parked = countParkedSlots();
    uint8_t lockedAll = 0, lockedEmpty = 0;
    for (int i = 0; i < 4; i++) {
        if (!isSlotLockedMaster(i)) continue;
        lockedAll++;
        if ((st.slots[i].flags & ((1 << 0) | (1 << 2))) == 0) lockedEmpty++;
    }
    const int freeSlots = max(0, 4 - (int)parked - (int)lockedEmpty);

    char hdr[28], bigTxt[16], subTxt[26], botTxt[30];
    const bool barOpen = (st.systemFlags & (1 << 3)) != 0;
    // Dong tren: so o KHOA + trang thai barie (thong tin cho xe ngoai cong); dong duoi: trang thai bo Master
    snprintf(hdr, sizeof(hdr), "LOCK %u  BARIE: %s", (unsigned)lockedAll, barOpen ? "OPEN" : "CLOSED");
    if (freeSlots > 0) snprintf(bigTxt, sizeof(bigTxt), "FREE %d/4", freeSlots);
    else               snprintf(bigTxt, sizeof(bigTxt), "FULL");
    snprintf(subTxt, sizeof(subTxt), "%u CAR", (unsigned)parked);
    snprintf(botTxt, sizeof(botTxt), "SEPCS MASTER  P%u  %s", (unsigned)st.priorityNum, mqtt.connected() ? "WEB:OK" : "WEB:--");

    u.firstPage();
    do {
        u.drawBox(0, 0, 128, 12);
        u.setDrawColor(0);
        u.setFont(u8g2_font_6x10_tr);
        u.drawStr(max(0, (128 - u.getStrWidth(hdr)) / 2), 9, hdr);   // "LOCK 0  BARIE: CLOSED" = 126 px
        u.setDrawColor(1);

        u.setFont(u8g2_font_fub20_tr);
        if (u.getStrWidth(bigTxt) > 124) u.setFont(u8g2_font_fub14_tr);   // "FREE 1/4" qua rong -> co chu nho hon
        int bigW = u.getStrWidth(bigTxt);
        u.drawStr(max(2, (128 - bigW) / 2), 37, bigTxt);

        u.setFont(u8g2_font_6x12_tf);
        int subW = u.getStrWidth(subTxt);
        u.drawStr(max(2, (128 - subW) / 2), 51, subTxt);

        u.drawHLine(0, 54, 128);
        u.setFont(u8g2_font_5x8_tr);
        u.drawStr(2, 63, botTxt);
    } while (u.nextPage());
}

static void renderLcd1602() {
    char l0[20], l1[20];
    if (!espNowLocked) {
        const unsigned int bar = (unsigned int)((millis() / 300UL) % 8UL);
        char prog[11];
        for (unsigned int i = 0; i < 8; i++) prog[i] = (i <= bar) ? '=' : ' ';
        prog[8] = '\0';
        snprintf(l0, sizeof(l0), everConnected ? "MAT TIN HIEU!" : "DANG KET NOI...");
        snprintf(l1, sizeof(l1), "[%s] CH%02u", prog, (unsigned)currentChannel);
        lcd1602.printLines(l0, l1);
        return;
    }
    if (millis() < connectedBannerUntilMs) {
        lcd1602.printLines("KET NOI THANH", "CONG! ESP32:OK");
        return;
    }
    if ((liveStatus.systemFlags & (1 << 0)) != 0) {
        snprintf(l0, sizeof(l0), "!! CANH BAO P0 !");
        snprintf(l1, sizeof(l1), "NGAT RELAY MO BR");
        lcd1602.printLines(l0, l1);
        return;
    }
    const uint8_t parked = min<uint8_t>(4, liveStatus.parkedCount);
    snprintf(l0, sizeof(l0), "SEPCS   %u/4 XE", (unsigned)parked);
    snprintf(l1, sizeof(l1), "O TRONG:%u/4 %s", (unsigned)(4 - parked), mqtt.connected() ? "OK" : "--");
    lcd1602.printLines(l0, l1);
}

void renderDisplay() {
    if (displayKind == DISP_NONE) return;
    if (displayKind == DISP_LCD_1602) {
        renderLcd1602();
        return;
    }
    if (!espNowLocked) {
        renderOledBootConnecting();
        return;
    }
    const unsigned long now = millis();
    if (now < loading100UntilMs) {
        loadingPctDisplay = 100;
        renderOledPixelLoading(100, false);
        return;
    }
    if (now < connectedBannerUntilMs) {
        renderOledConnectedSplash();
        return;
    }
    if ((liveStatus.systemFlags & (1 << 0)) != 0) {
        renderOledEmergency();
        return;
    }
    uint8_t misalignedMask = 0;
    for (int i = 0; i < 4; i++) {
        if ((liveStatus.slots[i].flags & (1 << 2)) != 0) misalignedMask |= (uint8_t)(1u << i);
    }
    // ESP8266 khong hien ma QR nua: ma QR chi hien tren OLED cua ESP32
    (void)misalignedMask;
    renderOledSimpleCount();   // Ngoai cong chi 1 man hinh FREE/FULL (khong chuyen trang)
}

