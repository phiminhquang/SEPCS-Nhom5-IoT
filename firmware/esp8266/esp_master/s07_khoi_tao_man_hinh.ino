// 7. QUET & KHOI TAO MAN HINH I2C
static void recoverI2cBus(uint8_t sda, uint8_t scl) {
    // Giai phong bus I2C neu OLED bi treo SDA=LOW sau khi reset ngang chung (9 xung SCL + STOP)
    // LUU Y QUAN TRONG TREN ESP8266 (core_esp8266_si2c.cpp):
    //   SDA_LOW/SCL_LOW chi ghi GPES (bat output open-drain) va mac dinh thanh ghi GPO == 0!
    //   GPO se bang 1 -> SDA_LOW/SCL_LOW KHONG BAO GIO keo xuong LOW -> I2C chet 100% (err=2)!
    pinMode(sda, INPUT_PULLUP);
    pinMode(scl, OUTPUT_OPEN_DRAIN);
    digitalWrite(scl, HIGH);
    delayMicroseconds(10);
    for (int i = 0; i < 9; i++) {
        digitalWrite(scl, LOW);
        delayMicroseconds(10);
        digitalWrite(scl, HIGH);
        delayMicroseconds(10);
    }
    pinMode(sda, OUTPUT_OPEN_DRAIN);
    digitalWrite(sda, LOW);
    delayMicroseconds(10);
    digitalWrite(scl, HIGH);
    delayMicroseconds(10);
    digitalWrite(sda, HIGH);
    delayMicroseconds(10);
    // BAT BUOC: dua ve INPUT_PULLUP (GPEC: tat output) ROI xoa GPO=0 (GPOC) de si2c hoat dong!
    pinMode(sda, INPUT_PULLUP);
    pinMode(scl, INPUT_PULLUP);
    digitalWrite(sda, LOW);
    digitalWrite(scl, LOW);
    delayMicroseconds(20);
}

static bool probeI2cAddr(uint8_t addr) {
    Wire.beginTransmission(addr);
    return (Wire.endTransmission() == 0);
}

static bool scanI2cPair(uint8_t sda, uint8_t scl, uint8_t& outAddr, uint8_t& outKind) {
    recoverI2cBus(sda, scl);
    const uint32_t clocks[2] = {50000UL, 100000UL};
    const uint8_t oledAddrs[2] = {0x3C, 0x3D};
    const uint8_t lcdAddrs[2]  = {0x27, 0x3F};

    for (int c = 0; c < 2; c++) {
        Wire.begin(sda, scl);
        Wire.setClock(clocks[c]);
        delay(12);
        for (int i = 0; i < 2; i++) {
            if (probeI2cAddr(oledAddrs[i])) {
                outAddr = oledAddrs[i];
                outKind = (uint8_t)(preferSsd1306 ? DISP_OLED_SSD1306 : DISP_OLED_SH1106);
                return true;
            }
        }
        for (int i = 0; i < 2; i++) {
            if (probeI2cAddr(lcdAddrs[i])) {
                outAddr = lcdAddrs[i];
                outKind = (uint8_t)DISP_LCD_1602;
                return true;
            }
        }
    }
    return false;
}

static int probePinExternalPullup(uint8_t gpio) {
    // Xa tu nhe xuong LOW roi tha troi INPUT: neu co tro keo len 4.7k-10k cua man hinh (dang co nguon) se bat len 1 ngay!
    pinMode(gpio, OUTPUT);
    digitalWrite(gpio, LOW);
    delayMicroseconds(60);
    pinMode(gpio, INPUT);
    delayMicroseconds(250);
    return digitalRead(gpio);
}

static void diagnoseEsp8266I2cBus() {
    Serial.println("================ [CHAN DOAN I2C ESP8266] ================");
    struct GpioProbe { uint8_t gpio; const char* name; };
    static const GpioProbe PINS[] = {
        { 14, "D5(GPIO14/SDA)" },
        { 12, "D6(GPIO12/SCL)" },
        { 5,  "D1(GPIO5)"      },
        { 4,  "D2(GPIO4)"      },
        { 13, "D7(GPIO13)"     }
    };
    int extScl = 0, extSda = 0, puScl = 0, puSda = 0;
    for (size_t i = 0; i < sizeof(PINS) / sizeof(PINS[0]); i++) {
        int extUp = probePinExternalPullup(PINS[i].gpio);
        pinMode(PINS[i].gpio, INPUT_PULLUP);
        delayMicroseconds(80);
        int intUp = digitalRead(PINS[i].gpio);
        if (PINS[i].gpio == PIN_I2C_SCL_DEFAULT) { extScl = extUp; puScl = intUp; }
        if (PINS[i].gpio == PIN_I2C_SDA_DEFAULT) { extSda = extUp; puSda = intUp; }
        Serial.printf("  %-15s: TroKeoNgoai=%d | PullUpNoi=%d %s\n",
                      PINS[i].name, extUp, intUp,
                      (extUp == 1) ? "[CO TRO KEO MAN HINH]" :
                      (intUp == 0 ? "[BI KEO XUONG GND!]" : "[DE TRONG / MAT NGUON]"));
    }

    struct PairScan { uint8_t sda; uint8_t scl; const char* label; };
    static const PairScan PAIRS[] = {
        { 14, 12, "D5(SDA)/D6(SCL)" },
        { 12, 14, "D6(SDA)/D5(SCL)" },
        { 4,  5,  "D2(SDA)/D1(SCL)" },
        { 5,  4,  "D1(SDA)/D2(SCL)" },
        { 13, 12, "D7(SDA)/D6(SCL)" },
        { 12, 13, "D6(SDA)/D7(SCL)" }
    };
    int totalFound = 0;
    for (size_t p = 0; p < sizeof(PAIRS) / sizeof(PAIRS[0]); p++) {
        recoverI2cBus(PAIRS[p].sda, PAIRS[p].scl);
        Wire.begin(PAIRS[p].sda, PAIRS[p].scl);
        Wire.setClock(50000);
        delay(10);
        int foundHere = 0;
        for (uint8_t a = 0x03; a <= 0x77; a++) {
            Wire.beginTransmission(a);
            uint8_t err = Wire.endTransmission();
            if (err == 0) {
                Serial.printf("  [TIM THAY I2C] %s @ 0x%02X (50kHz)\n", PAIRS[p].label, a);
                foundHere++;
                totalFound++;
            }
        }
        if (p == 0 && foundHere == 0) {
            Wire.beginTransmission(0x3C); uint8_t e3c = Wire.endTransmission();
            Wire.beginTransmission(0x27); uint8_t e27 = Wire.endTransmission();
            Serial.printf("  [D5/D6 RAW] err(0x3C)=%u | err(0x27)=%u (0=OK, 2=Khong phan hoi, 4=Loi bus)\n",
                          (unsigned)e3c, (unsigned)e27);
        }
    }
    if (totalFound == 0) {
        if (puScl == 0 || puSda == 0) {
            Serial.println("[KET LUAN I2C] Chan D5/D6 dang bi keo xuong GND (chap chan hoac cam nguoc VCC/GND)!");
        } else if (extScl == 0 && extSda == 0) {
            Serial.println("[KET LUAN I2C] KHONG CO tro keo len tren ca D5 & D6 -> Man hinh CHUA CO NGUON (VCC/GND) hoac LONG/DUT DAY D5/D6!");
        } else if (extScl == 0 || extSda == 0) {
            Serial.printf("[KET LUAN I2C] Chi co 1 chan tiep xuc (D5=%d, D6=%d) -> LONG/DUT 1 DAY tin hieu!\n", extSda, extScl);
        } else {
            Serial.println("[KET LUAN I2C] Ca D5 & D6 deu co tro keo 3.3V nhung chip man hinh khong ACK (kiem tra lai GND/VCC/chip)!");
        }
    }
    Serial.println("=========================================================");
}

bool initI2cDisplay(bool verbose) {
    uint8_t foundAddr = 0;
    uint8_t foundKindRaw = (uint8_t)DISP_NONE;
    uint8_t foundSda = PIN_I2C_SDA_DEFAULT;
    uint8_t foundScl = PIN_I2C_SCL_DEFAULT;

    struct PinPair { uint8_t sda; uint8_t scl; const char* label; };
    static const PinPair PAIRS[] = {
        { 14, 12, "D5(GPIO14)/D6(GPIO12) [CHINH]" },
        { 12, 14, "D6(GPIO12)/D5(GPIO14) [DAO]"   },
        { 4,  5,  "D2(GPIO4)/D1(GPIO5) [DU PHONG]"},
        { 5,  4,  "D1(GPIO5)/D2(GPIO4) [DAO]"     }
    };

    const char* matchedLabel = PAIRS[0].label;
    for (size_t p = 0; p < (sizeof(PAIRS) / sizeof(PAIRS[0])); p++) {
        if (scanI2cPair(PAIRS[p].sda, PAIRS[p].scl, foundAddr, foundKindRaw)) {
            foundSda = PAIRS[p].sda;
            foundScl = PAIRS[p].scl;
            matchedLabel = PAIRS[p].label;
            break;
        }
    }

    pinMode(PIN_STATUS_LED, OUTPUT);
    digitalWrite(PIN_STATUS_LED, HIGH);
    pinMode(PIN_BTN_MODE, INPUT_PULLUP);

    DisplayKind foundKind = static_cast<DisplayKind>(foundKindRaw);
    if (foundKind == DISP_NONE) {
        displayKind = DISP_NONE;
        displayAddr = 0x00;
        if (verbose) {
            Serial.println("[I2C] Chua thay man hinh (0x3C/0x3D OLED hoac 0x27/0x3F LCD). Kiem tra D5=SDA, D6=SCL.");
            diagnoseEsp8266I2cBus();
        }
        return false;
    }

    activeSdaPin = foundSda;
    activeSclPin = foundScl;
    displayAddr  = foundAddr;
    displayKind  = foundKind;

    pinMode(activeSdaPin, INPUT_PULLUP);
    pinMode(activeSclPin, INPUT_PULLUP);
    digitalWrite(activeSdaPin, LOW);
    digitalWrite(activeSclPin, LOW);
    Wire.begin(activeSdaPin, activeSclPin);
    Wire.setClock(100000);

    if (displayKind == DISP_OLED_SH1106 || displayKind == DISP_OLED_SSD1306) {
        activeOled = (displayKind == DISP_OLED_SSD1306)
                         ? static_cast<U8G2*>(&oledSsd1306)
                         : static_cast<U8G2*>(&oledSh1106);
        activeOled->getU8x8()->pins[U8X8_PIN_I2C_DATA]  = activeSdaPin;
        activeOled->getU8x8()->pins[U8X8_PIN_I2C_CLOCK] = activeSclPin;
        activeOled->setBusClock(100000);
        activeOled->setI2CAddress((uint8_t)(displayAddr << 1));
        activeOled->begin();
        activeOled->setDisplayRotation(oledFlipped180 ? U8G2_R2 : U8G2_R0);
        activeOled->setContrast(255);
        activeOled->setPowerSave(0);
        // Gui kem lenh bat bom dien ap noi de sang 100% cho ca SSD1306/SSD1315
        if (displayKind == DISP_OLED_SSD1306) {
            const uint8_t wakeSeq[] = {0x8D, 0x14, 0xA4, 0xA6, 0xAF};
            Wire.beginTransmission(displayAddr);
            Wire.write(0x00);
            Wire.write(wakeSeq, sizeof(wakeSeq));
            Wire.endTransmission();
        }
    } else if (displayKind == DISP_LCD_1602) {
        lcd1602.begin(displayAddr);
    }

    Serial.printf("[I2C] SAN SANG %s @ 0x%02X | %s | xoay=%s\n",
                  displayKind == DISP_OLED_SH1106 ? "OLED SH1106" :
                  (displayKind == DISP_OLED_SSD1306 ? "OLED SSD1306/1315" : "LCD 16x2"),
                  displayAddr, matchedLabel, oledFlipped180 ? "180" : "0");
    return true;
}

