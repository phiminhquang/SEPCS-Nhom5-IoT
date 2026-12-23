// 11. KET NOI WI-FI & EMQX CLOUD (MASTER)
void connectWifiProfilesOnBoot() {
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    wifi_set_sleep_type(NONE_SLEEP_T);
    WiFi.disconnect();
    delay(60);

    loadingPctDisplay = 10;
    snprintf(bootStageText, sizeof(bootStageText), "Quet 2.4GHz...");
    renderDisplay();

    int nScan = WiFi.scanNetworks(false, false);
    // 21/12: thu mang da biet co SONG MANH NHAT truoc (dang o T4 thi vao T4)
    int32_t bestRssi[WIFI_PROFILE_COUNT];
    for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) bestRssi[k] = -1000;
    for (int i = 0; i < nScan; i++) {
        String s = WiFi.SSID(i);
        for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
            const char* ps = nullptr; const char* pp = nullptr;
            if (getWifiProfile(k, ps, pp) && s == ps && WiFi.RSSI(i) > bestRssi[k]) bestRssi[k] = WiFi.RSSI(i);
        }
    }
    WiFi.scanDelete();

    uint8_t order[WIFI_PROFILE_COUNT];
    uint8_t cnt = 0;
    bool used[WIFI_PROFILE_COUNT] = {};
    for (uint8_t r = 0; r < WIFI_PROFILE_COUNT; r++) {
        int best = -1;
        for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
            const char* ps = nullptr; const char* pp = nullptr;
            if (used[k] || bestRssi[k] <= -1000 || !getWifiProfile(k, ps, pp)) continue;
            if (best < 0 || wifiRank(k, bestRssi[k]) > wifiRank((uint8_t)best, bestRssi[best])) best = k;
        }
        if (best < 0) break;
        used[best] = true;
        order[cnt++] = (uint8_t)best;
    }
    for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {
        const char* ps = nullptr; const char* pp = nullptr;
        if (!used[k] && getWifiProfile(k, ps, pp)) order[cnt++] = k;
    }

    for (uint8_t i = 0; i < cnt && WiFi.status() != WL_CONNECTED; i++) {
        activeWifiSlot = order[i];
        const char* ssid = nullptr; const char* pass = nullptr;
        if (!getWifiProfile(activeWifiSlot, ssid, pass)) continue;
        wifiConnectingNow = true;
        snprintf(bootStageText, sizeof(bootStageText), "%s", ssid);
        renderDisplay();
        Serial.printf("[WIFI] Master dang ket noi '%s'...", ssid);
        if (strlen(pass) > 0) WiFi.begin(ssid, pass);
        else                  WiFi.begin(ssid);

        unsigned long t0 = millis();
        unsigned long lastAnim = 0;
        while (WiFi.status() != WL_CONNECTED && millis() - t0 < 12000UL) {
            if (millis() - lastAnim >= LOADING_REFRESH_MS) {
                lastAnim = millis();
                renderDisplay();
            }
            delay(35);
            yield();
        }
        Serial.println();
    }
    wifiConnectingNow = false;
    lastWifiTryMs = millis();

    if (WiFi.status() == WL_CONNECTED) {
        currentChannel = (uint8_t)WiFi.channel();
        loadingPctDisplay = max<uint8_t>(loadingPctDisplay, 65);
        snprintf(bootStageText, sizeof(bootStageText), "OK CH%02u", (unsigned)currentChannel);
        Serial.printf("[WIFI] Master DA KET NOI '%s' | IP=%s | CH=%u\n",
                      WiFi.SSID().c_str(), WiFi.localIP().toString().c_str(), (unsigned)currentChannel);
    } else {
        snprintf(bootStageText, sizeof(bootStageText), "Offline");
        Serial.println("[WIFI] Chua noi duoc Wi-Fi -> chay che do ESP-NOW offline & tu noi lai Wi-Fi.");
    }
}

// Chot dia chi broker truoc moi lan ket noi:
//  - TLS (cloud): ten mien MQTT_HOST.
//  - Noi bo: SEPCS_SECRET_MQTT_LAN_HOST neu co, nguoc lai gateway Wi-Fi (may tinh phat hotspot = 192.168.137.1).
void resolveMqttBroker() {
#if MQTT_USE_TLS
    snprintf(mqttBrokerText, sizeof(mqttBrokerText), "%s:%u", MQTT_HOST, MQTT_PORT);
#else
    IPAddress ip;
    if (!(strlen(MQTT_HOST) > 0 && ip.fromString(MQTT_HOST))) ip = WiFi.gatewayIP();
    mqtt.setServer(ip, MQTT_PORT);
    snprintf(mqttBrokerText, sizeof(mqttBrokerText), "%s:%u", ip.toString().c_str(), MQTT_PORT);
#endif
}

void ensureMasterWifiAndMqtt() {
    const unsigned long now = millis();
    if (WiFi.status() != WL_CONNECTED) {
        if (wifiConnectingNow && (now - lastWifiTryMs) < WIFI_CONNECT_GUARD_MS) {
            return; // Dang cho WiFi.begin() hoan tat, KHONG ngat giua chung!
        }
        wifiConnectingNow = false;
        if (now - lastWifiTryMs >= WIFI_RETRY_MS) {
            lastWifiTryMs = now;
            // Uu tien quet nhanh xem mang nao dang phat de noi dung SSID
            int nS = WiFi.scanNetworks(false, false);
            int pickSlot = -1;
            int32_t pickRssi = -1000;
            for (uint8_t k = 0; k < WIFI_PROFILE_COUNT; k++) {   // 21/12: chon mang da biet co song manh nhat
                const char* ps = nullptr; const char* pp = nullptr;
                if (!getWifiProfile(k, ps, pp)) continue;
                for (int i = 0; i < nS; i++) {
                    if (WiFi.SSID(i) == ps && wifiRank(k, WiFi.RSSI(i)) > pickRssi) { pickSlot = (int)k; pickRssi = wifiRank(k, WiFi.RSSI(i)); }
                }
            }
            WiFi.scanDelete();
            activeWifiSlot = (pickSlot >= 0) ? (uint8_t)pickSlot : 0;
            const char* ssid = nullptr; const char* pass = nullptr;
            if (getWifiProfile(activeWifiSlot, ssid, pass) && ssid && strlen(ssid) > 0) {
                wifiConnectingNow = true;
                snprintf(bootStageText, sizeof(bootStageText), "%s", ssid);
                Serial.printf("[WIFI] Thu noi lai '%s'...\n", ssid);
                if (strlen(pass) > 0) WiFi.begin(ssid, pass);
                else                  WiFi.begin(ssid);
            }
        }
        return;
    }
    wifiConnectingNow = false;

    uint8_t wCh = (uint8_t)WiFi.channel();
    if (wCh >= 1 && wCh <= 13 && wCh != currentChannel) {
        syncEspNowPeerChannel(wCh);
    }

    if (mqtt.connected()) return;
    if (now - lastMqttTryMs < MQTT_RETRY_MS) return;
    lastMqttTryMs = now;

    String cid = "sepcs-master8266-" + String(ESP.getChipId(), HEX);
    String lwtTopic = String(MQTT_PREFIX) + "/lwt";
    String ctlTopic = String(MQTT_PREFIX) + "/control";

    resolveMqttBroker();
    Serial.printf("[MQTT] Master ket noi broker %s (Heap=%uB)... ",
                  mqttBrokerText, (unsigned)ESP.getFreeHeap());
    if (mqtt.connect(cid.c_str(), MQTT_USER, MQTT_PASS, lwtTopic.c_str(), 1, true, "offline")) {
        Serial.println("THANH CONG!");
        // Chi bao LWT "online" khi da ghep cap voi ESP32 Slave (tranh Web hien so lieu cu khi ESP32 dang tat!)
        mqtt.publish(lwtTopic.c_str(), espNowLocked ? "online" : "offline", true);
        mqtt.subscribe(ctlTopic.c_str(), 1);
        if (hasValidData && espNowLocked) {
            publishMasterStatusToWeb(true);
        }
        renderDisplay();
    } else {
        Serial.printf("THAT BAI (rc=%d, Heap=%uB)\n", mqtt.state(), (unsigned)ESP.getFreeHeap());
    }
}

