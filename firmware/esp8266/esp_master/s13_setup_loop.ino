// 13. SETUP & LOOP
void setup() {
    Serial.begin(115200);
    delay(250);
    Serial.println("\n=======================================================");
    Serial.println("  SEPCS [ESP8266 MASTER] — GATEWAY WEB + MAN HINH I2C");
    Serial.println("=======================================================");

    pinMode(PIN_STATUS_LED, OUTPUT);
    digitalWrite(PIN_STATUS_LED, HIGH);
    pinMode(PIN_BTN_MODE, INPUT_PULLUP);
    // Chan trong khong de float: D1(GPIO5) / D2(GPIO4) / D7(GPIO13) -> PULLUP noi (initI2cDisplay se cau hinh lai neu dung lam I2C);
    // D0(GPIO16) chi co PULLDOWN noi; D8(GPIO15) da co tro keo xuong tren NodeMCU (bat buoc LOW luc boot) -> chi INPUT
    pinMode(5, INPUT_PULLUP);
    pinMode(4, INPUT_PULLUP);
    pinMode(13, INPUT_PULLUP);
    pinMode(16, INPUT_PULLDOWN_16);
    pinMode(15, INPUT);

    // 1. Khoi tao man hinh I2C ngay lap tuc de hien trang thai khoi dong
    initI2cDisplay(true);
    renderDisplay();

    // 2. Ket noi Wi-Fi truoc de khoa dung kenh Wi-Fi trung voi ESP32 Slave (COM3)
    connectWifiProfilesOnBoot();

    // 3. Khoi tao ESP-NOW (sau khi Wi-Fi da chon kenh!)
    if (esp_now_init() != 0) {
        Serial.println("[ESP-NOW] LOI esp_now_init()! Khoi dong lai sau 2s...");
        delay(2000);
        ESP.restart();
    }
    espNowReady = true;
    esp_now_set_self_role(ESP_NOW_ROLE_COMBO);
    esp_now_register_send_cb(onEspNowDataSent);
    esp_now_register_recv_cb(onEspNowDataRecv);

    if (WiFi.status() == WL_CONNECTED) {
        syncEspNowPeerChannel((uint8_t)WiFi.channel());
    } else {
        setOfflineEspNowChannel(1);
    }

    // 4. Cau hinh broker MQTT (dia chi chot luc ket noi - resolveMqttBroker)
#if MQTT_USE_TLS
    mqttNet.setInsecure();
    mqttNet.setBufferSizes(2048, 2048);
    mqtt.setServer(MQTT_HOST, MQTT_PORT);
#endif
    mqtt.setBufferSize(3072);
    mqtt.setKeepAlive(30);
    mqtt.setSocketTimeout(5);
    mqtt.setCallback(onMqttMessage);

    // 5. Ban ngay goi PING tim ESP32 Slave
    sendEspNowPing(false);
    lastPingMs = millis();
    renderDisplay();

    Serial.printf("[MASTER] MAC=%s | CH=%u | San sang ghep cap ESP32 Slave & day Web!\n",
                  WiFi.macAddress().c_str(), (unsigned)currentChannel);
}

void loop() {
    const unsigned long now = millis();

    handleSerialCommands();
    handleModeButton();
    ensureMasterWifiAndMqtt();
    if (mqtt.connected()) {
        mqtt.loop();
        publishSepcsQueuedAck();
    }

    // 1. Xu ly goi ESP-NOW tu ESP32 Slave
    if (rxPacketPending) {
        noInterrupts();
        SepcsEspNowStatus pkt = rxStagingPkt;
        uint8_t srcMac[6];
        memcpy(srcMac, rxStagingMac, 6);
        rxPacketPending = false;
        interrupts();

        const bool firstLock  = !espNowLocked;
        const bool macChanged = (memcmp(esp32PeerMac, srcMac, 6) != 0);

        liveStatus      = pkt;
        hasValidData    = true;
        espNowLocked    = true;
        everConnected   = true;
        rxCount++;
        lastValidRxMs   = now;
        ledBlinkUntilMs = now + 40UL;

        if (firstLock || macChanged) {
            memcpy(esp32PeerMac, srcMac, 6);
            uint8_t targetCh = (WiFi.status() == WL_CONNECTED)
                                   ? (uint8_t)WiFi.channel()
                                   : ((pkt.wifiChannel >= 1 && pkt.wifiChannel <= 13) ? pkt.wifiChannel : currentChannel);
            if (WiFi.status() != WL_CONNECTED) setOfflineEspNowChannel(targetCh);
            else                               syncEspNowPeerChannel(targetCh);

            const uint8_t peerCh = getEffectivePeerChannel(targetCh);
            if (!esp_now_is_peer_exist(esp32PeerMac)) {
                esp_now_add_peer(esp32PeerMac, ESP_NOW_ROLE_COMBO, peerCh, NULL, 0);
            } else {
                esp_now_set_peer_channel(esp32PeerMac, peerCh);
            }
            loading100UntilMs      = now + LOADING_100_HOLD_MS;
            connectedBannerUntilMs = loading100UntilMs + CONNECTED_BANNER_MS;
            Serial.printf("\n[MASTER <-> SLAVE] DA KET NOI ESP32! MAC=%02X:%02X:%02X:%02X:%02X:%02X | CH=%u | Xe=%u/4\n",
                          esp32PeerMac[0], esp32PeerMac[1], esp32PeerMac[2],
                          esp32PeerMac[3], esp32PeerMac[4], esp32PeerMac[5],
                          (unsigned)targetCh, (unsigned)pkt.parkedCount);
            if (mqtt.connected()) {
                String lwtTopic = String(MQTT_PREFIX) + "/lwt";
                mqtt.publish(lwtTopic.c_str(), "online", true);
            }
            sendEspNowPing(true);
            lastPingMs = now;
        }

        // Day ngay len Web neu trang thai thay doi (0ms cho!)
        uint32_t curHash = computeLiveStatusHash();
        if (mqtt.connected() && (firstLock || curHash != lastPubSigHash)) {
            publishMasterStatusToWeb(firstLock);
        }

        renderDisplay();
        lastDisplayMs = now;
    }

    // 2. Kiem tra mat ket noi voi ESP32 Slave (> 6.5s) -> cap nhat LWT "offline" ngay de Web khong treo so cu!
    if (espNowLocked && (now - lastValidRxMs > LINK_TIMEOUT_MS)) {
        espNowLocked = false;
        Serial.println("[MASTER] Mat tin hieu ESP32 Slave (>6.5s) -> bao Web offline & tu dong ket noi lai...");
        if (mqtt.connected()) {
            String lwtTopic = String(MQTT_PREFIX) + "/lwt";
            mqtt.publish(lwtTopic.c_str(), "offline", true);
        }
        renderDisplay();
        lastDisplayMs = now;
    }

    // 3. Chu dong gui PING tim/giu ket noi voi ESP32 Slave
    if (!espNowLocked) {
        if (WiFi.status() == WL_CONNECTED) {
            if (now - lastPingMs >= PING_SEARCH_MS) {
                lastPingMs = now;
                syncEspNowPeerChannel((uint8_t)WiFi.channel());
                sendEspNowPing(false);
            }
        } else if (!wifiConnectingNow) {
            // Chi quet kenh ESP-NOW 1..13 khi KHONG trong cua so cho WiFi.begin()
            if (now - lastPingMs >= CHANNEL_HOP_MS) {
                lastPingMs = now;
                setOfflineEspNowChannel((uint8_t)((currentChannel % 13) + 1));
                sendEspNowPing(false);
            }
        }
    } else if (now - lastPingMs >= KEEPALIVE_PING_MS) {
        lastPingMs = now;
        sendEspNowPing(true);
    }

    // 4. Day heartbeat /status dinh ky len EMQX/Web (1.5s)
    if (mqtt.connected() && espNowLocked && hasValidData && (now - lastMqttPubMs >= MQTT_HEARTBEAT_MS)) {
        publishMasterStatusToWeb(false);
    }

    // 5. Cam nong man hinh I2C neu luc khoi dong chua thay
    if (displayKind == DISP_NONE && (now - lastI2cRetryMs >= I2C_HOTPLUG_MS)) {
        lastI2cRetryMs = now;
        if (initI2cDisplay(false)) renderDisplay();
    }

    // 6. Lam moi man hinh dinh ky (90ms luc dang loading/hieu ung -> 300ms khi on dinh)
    const uint32_t dispInterval = (!espNowLocked || now < connectedBannerUntilMs) ? LOADING_REFRESH_MS : DISPLAY_REFRESH_MS;
    if (now - lastDisplayMs >= dispInterval) {
        lastDisplayMs = now;
        renderDisplay();
    }

    // 7. LED bao trang thai tren NodeMCU
    const bool isEmerg = espNowLocked && ((liveStatus.systemFlags & (1 << 0)) != 0);
    if (isEmerg) {
        digitalWrite(PIN_STATUS_LED, ((now / 150UL) % 2UL == 0) ? LOW : HIGH);
    } else if (now < ledBlinkUntilMs) {
        digitalWrite(PIN_STATUS_LED, LOW);
    } else {
        digitalWrite(PIN_STATUS_LED, HIGH);
    }

    // 8. In bao cao gon moi 6 giay
    if (now - lastSerialLogMs >= 6000UL) {
        lastSerialLogMs = now;
        printDiagnosticSummary();
    }

    yield();
}
