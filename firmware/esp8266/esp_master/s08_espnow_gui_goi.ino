// 8. DIEU KHIEN KENH & GUI GOI ESP-NOW (PING + CMD)
static uint8_t getEffectivePeerChannel(uint8_t ch) {
    // Tren ESP8266 WIFI_STA da ket noi router: peer channel = 0 de bam dung kenh STA hien tai
    if (WiFi.status() == WL_CONNECTED) return 0;
    return (ch >= 1 && ch <= 13) ? ch : 1;
}

static void syncEspNowPeerChannel(uint8_t ch) {
    if (ch < 1 || ch > 13) ch = 1;
    currentChannel = ch;
    if (!espNowReady) return;
    const uint8_t peerCh = getEffectivePeerChannel(ch);
    if (esp_now_is_peer_exist(ESPNOW_BROADCAST_MAC)) {
        esp_now_set_peer_channel(ESPNOW_BROADCAST_MAC, peerCh);
    } else {
        esp_now_add_peer(ESPNOW_BROADCAST_MAC, ESP_NOW_ROLE_COMBO, peerCh, NULL, 0);
    }
    if (espNowLocked && esp_now_is_peer_exist(esp32PeerMac)) {
        esp_now_set_peer_channel(esp32PeerMac, peerCh);
    }
}

static void setOfflineEspNowChannel(uint8_t ch) {
    if (ch < 1 || ch > 13) ch = 1;
    wifi_set_channel(ch);
    syncEspNowPeerChannel(ch);
}

static void sendEspNowPing(bool toSlaveOnly) {
    (void)toSlaveOnly;
    if (!espNowReady) return;
    SepcsEspNowPing ping = {};
    memcpy(ping.magic, SEPCS_ESPNOW_MAGIC, 4);
    ping.ver         = SEPCS_ESPNOW_VER;
    ping.msgType     = SEPCS_MSG_PING;
    ping.channel     = currentChannel;
    ping.displayType = (uint8_t)displayKind;
    ping.seq         = ++txPingCount;
    uint8_t mf       = 0;
    if (WiFi.status() == WL_CONNECTED) mf |= (1 << 0);
    if (mqtt.connected())              mf |= (1 << 1);
    ping.masterFlags = mf;
    ping.checksum    = calcSepcsEspNowChecksum(reinterpret_cast<const uint8_t*>(&ping), sizeof(SepcsEspNowPing) - 1);

    // Luon gui PING qua broadcast tren dung kenh STA de ESP32 Slave (ca khi vua reboot) nhan 100% khong roi!
    esp_now_send(ESPNOW_BROADCAST_MAC, reinterpret_cast<uint8_t*>(&ping), sizeof(ping));
}

static bool forwardControlCmdToSlave(const uint8_t* payload, unsigned int length) {
    if (!espNowReady || !payload || length == 0) return false;
    if (length > 200) { Serial.println("[MASTER] Control frame too large; refusing truncated JSON."); return false; }

    SepcsEspNowCmd cmd = {};
    memcpy(cmd.magic, SEPCS_ESPNOW_MAGIC, 4);
    cmd.ver     = SEPCS_ESPNOW_VER;
    cmd.msgType = SEPCS_MSG_CMD;
    cmd.seq     = ++txCmdCount;
    cmd.jsonLen = (uint8_t)length;
    memcpy(cmd.jsonBody, payload, length);
    cmd.checksum = calcSepcsEspNowChecksum(reinterpret_cast<const uint8_t*>(&cmd), sizeof(SepcsEspNowCmd) - 1);

    // Dung broadcast tren kenh STA (da chung minh 100% thong giua ESP8266 <-> ESP32, khong bi drop boi STA unicast ACK)
    int rc = esp_now_send(ESPNOW_BROADCAST_MAC, reinterpret_cast<uint8_t*>(&cmd), sizeof(cmd));
    Serial.printf("[MASTER -> SLAVE] Forward /control (%uB, seq=%lu) -> %s\n",
                  (unsigned)length, (unsigned long)cmd.seq, rc == 0 ? "OK" : "ERR");
    return (rc == 0);
}

