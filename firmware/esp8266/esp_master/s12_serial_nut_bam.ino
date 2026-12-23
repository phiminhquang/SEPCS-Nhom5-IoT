// 12. SERIAL DIAGNOSTICS & NUT BAM
void printDiagnosticSummary() {
    char dispInfo[24];
    formatDisplayInfo(dispInfo, sizeof(dispInfo));
    Serial.println("-----------------------------------------------------------");
    Serial.printf("[MASTER ESP8266] MAC=%s | WiFi=%s (IP=%s, CH=%u) | MQTT=%s | Heap=%uB\n",
                  WiFi.macAddress().c_str(),
                  WiFi.status() == WL_CONNECTED ? "OK" : "OFF",
                  WiFi.localIP().toString().c_str(), (unsigned)currentChannel,
                  mqtt.connected() ? "ONLINE" : "OFFLINE", (unsigned)ESP.getFreeHeap());
    Serial.printf("[MAN HINH I2C]   %s | Chan=%s (SDA=GPIO%u, SCL=GPIO%u) | Xoay=%s\n",
                  dispInfo, getActivePinsLabel(), (unsigned)activeSdaPin, (unsigned)activeSclPin,
                  oledFlipped180 ? "180" : "0");
    Serial.printf("[ESP-NOW]        Slave=%s | RX=%lu (bad=%lu) | PING=%lu (ok=%lu/err=%lu) | CMD=%lu | PUB=%lu (err=%lu, %dB)\n",
                  espNowLocked ? "DA KET NOI" : "DANG TIM",
                  (unsigned long)rxCount, (unsigned long)rxBadCount,
                  (unsigned long)txPingCount, (unsigned long)txOkCount, (unsigned long)txFailCount,
                  (unsigned long)txCmdCount, (unsigned long)mqttPubCount, (unsigned long)mqttPubFailCount, lastPubBytes);
    if (hasValidData) {
        Serial.printf("[SLAVE ESP32]    MAC=%02X:%02X:%02X:%02X:%02X:%02X | IP=%u.%u.%u.%u | Xe=%u/4 (Trong:%u/4) | P%u\n",
                      esp32PeerMac[0], esp32PeerMac[1], esp32PeerMac[2],
                      esp32PeerMac[3], esp32PeerMac[4], esp32PeerMac[5],
                      (unsigned)liveStatus.ipOctets[0], (unsigned)liveStatus.ipOctets[1],
                      (unsigned)liveStatus.ipOctets[2], (unsigned)liveStatus.ipOctets[3],
                      (unsigned)liveStatus.parkedCount, (unsigned)(4 - min<uint8_t>(4, liveStatus.parkedCount)),
                      (unsigned)liveStatus.priorityNum);
    }
    Serial.println("-----------------------------------------------------------");
}

void handleSerialCommands() {
    if (!Serial.available()) return;
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.length() == 0) return;

    if (cmd.equalsIgnoreCase("INFO")) {
        printDiagnosticSummary();
    } else if (cmd.equalsIgnoreCase("I2C")) {
        diagnoseEsp8266I2cBus();
        if (initI2cDisplay(false)) renderDisplay();
    } else if (cmd.equalsIgnoreCase("SCAN")) {
        initI2cDisplay(true);
        renderDisplay();
    } else if (cmd.equalsIgnoreCase("RESYNC")) {
        espNowLocked = false;
        sendEspNowPing(false);
        renderDisplay();
    } else if (cmd.equalsIgnoreCase("SH1106")) {
        preferSsd1306 = false;
        initI2cDisplay(true);
        renderDisplay();
    } else if (cmd.equalsIgnoreCase("SSD1306")) {
        preferSsd1306 = true;
        initI2cDisplay(true);
        renderDisplay();
    } else if (cmd.equalsIgnoreCase("FLIP")) {
        oledFlipped180 = !oledFlipped180;
        if (displayKind == DISP_OLED_SH1106 || displayKind == DISP_OLED_SSD1306) {
            activeOled->setDisplayRotation(oledFlipped180 ? U8G2_R2 : U8G2_R0);
            renderDisplay();
        }
        Serial.printf("[UI] Xoay man hinh -> %s do\n", oledFlipped180 ? "180" : "0");
    }
}

void handleModeButton() {
    const bool reading = digitalRead(PIN_BTN_MODE);
    const unsigned long now = millis();
    if (reading != lastBtnState && (now - lastBtnChangeMs > 60UL)) {
        lastBtnChangeMs = now;
        lastBtnState = reading;
        if (reading == LOW) renderDisplay();   // Chi ve lai man hinh FREE/FULL (khong con chuyen trang)
    }
}

