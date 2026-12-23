#if ENABLE_ESPNOW_DISPLAY
// 11B. ESP-NOW v2 BRIDGE (ESP32 SLAVE <-> ESP8266 MASTER COM4)
void applyControlJson(const String& body, bool alsoPublishMqtt = true);
static void reattachChargerPwm(int i);
static int8_t probePinRaw(uint8_t p);

constexpr uint8_t SEPCS_ESPNOW_MAGIC[4] = {'S', 'P', 'E', 'N'};
constexpr uint8_t SEPCS_ESPNOW_VER      = 3;
constexpr uint8_t SEPCS_MSG_STATUS      = 0x01; // Slave (ESP32) -> Master (ESP8266)
constexpr uint8_t SEPCS_MSG_PING        = 0x02; // Master (ESP8266) -> Slave (ESP32)
constexpr uint8_t SEPCS_MSG_CMD         = 0x03; // Master (ESP8266) -> Slave (ESP32): Lenh /control tu Web

struct __attribute__((packed)) SepcsEspNowPing {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_PING
    uint8_t  channel;
    uint8_t  displayType;
    uint32_t seq;
    uint8_t  masterFlags;  // bit0=masterWifiOk, bit1=masterMqttOk
    uint8_t  checksum;
};

struct __attribute__((packed)) SepcsEspNowCmd {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_CMD
    uint32_t seq;
    uint8_t  jsonLen;      // <= 200
    char     jsonBody[200];
    uint8_t  checksum;
};

struct __attribute__((packed)) SepcsSlotCompact {
    uint8_t  flags;            // bit0=occupied, bit1=charging, bit2=alignBlocked, bit3=tempFault, bit4=tempOk, bit5=ultraOk, bit6=occludedBlocked, bit7=tempActive
    uint8_t  flags2;           // bit0..1=alignCode(0=NONE,1=ALIGNED,2=TILTED,3=MISALIGNED), bit2..3=cableCode(0=NONE,1=IN_SLOT,2=CONNECTED), bit4=ultraOor, bit5=chargeFull, bit6..7=targetSoc(0=100%,1=80%,2=90%)
    int16_t  tempX10;          // Nhiet do x10 (-999 = khong hop le)
    int16_t  rorX100;          // Toc do tang nhiet RoR x100 C/s (vd 50 = +0.50 C/s)
    uint16_t distMm;           // Khoang cach mm (0xFFFF = khong hop le / ngoai tam)
    uint8_t  confirmSec;       // bit0..5 = giay xac nhan do xe (0..15), bit6..7 = ly do ngat sac (0=khong,1=MANUAL,2=UNPLUG,3=RELAY)
    uint8_t  confirmTargetSec; // 3 (Camera + sieu am) hoac 15 (chi sieu am)
    uint8_t  chargePct;        // 0..100 PWM
    uint8_t  socPct;           // 0..100 SoC mo phong (255 = khong co phien)
};

struct __attribute__((packed)) SepcsEspNowStatus {
    uint8_t  magic[4];
    uint8_t  ver;
    uint8_t  msgType;      // SEPCS_MSG_STATUS
    uint8_t  wifiChannel;
    uint32_t seq;
    char bootId[33];
    uint64_t lastCommandSeq;
    uint8_t  priorityNum;  // 0..5
    uint8_t  fsmCode;      // 0=NORMAL, 1=WARNING, 2=TRIPPED, 3=FAULT, 4=STOPPED
    uint8_t  parkedCount;  // 0..4
    uint8_t  systemFlags;  // bit0=emergency, bit1=safeForReset, bit2=relayClosed, bit3=barrierOpen, bit4=buzzerOn, bit5=camOnline, bit6=camOccluded, bit7=edgePaired
    uint8_t  netFlags;     // bit0=wifiConnected, bit1=mqttConnected, bit2=anyTempActive, bit3=gasOk, bit4-7=tripSources
    int16_t  maxTempX10;   // Nhiet do cao nhat x10 (-999 = N/A)
    uint16_t gasAdc;       // ADC 0..3700
    uint8_t  gasPct;       // 0..100
    uint8_t  fanPct;       // 0..100
    uint16_t resetWaitMs;  // 0..5000
    uint8_t  ipOctets[4];
    uint8_t  webIpOctets[4];
    SepcsSlotCompact slots[4];
    uint8_t  checksum;
};

static const uint8_t ESPNOW_BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
bool          espNowReady            = false;
uint32_t      espNowSeq              = 0;
uint32_t      espNowTxCount          = 0;
uint32_t      espNowTxOkCount        = 0;
uint32_t      espNowRxPingCount      = 0;
uint32_t      espNowRxCmdCount       = 0;
unsigned long lastEspNowPushMs       = 0;
unsigned long lastEspNowPeerRxMs     = 0;
bool          espNowPeerPaired       = false;
bool          espNowMasterMqttOk     = false;
uint8_t       espNowPeerMac[6]       = {0, 0, 0, 0, 0, 0};
uint8_t       espNowPeerDispType     = 0;
volatile bool espNowPingPending      = false;
uint8_t       espNowPendingMac[6]    = {0, 0, 0, 0, 0, 0};
volatile uint8_t espNowPendingDisp   = 0;
volatile uint8_t espNowPendingMFlags = 0;
volatile bool espNowCmdPending       = false;
uint8_t       espNowCmdSrcMac[6]     = {0, 0, 0, 0, 0, 0};
uint8_t       espNowCmdLen           = 0;
char          espNowCmdBuf[204]      = {0};

static uint8_t calcSepcsEspNowChecksum(const uint8_t* buf, size_t len) {
    uint8_t c = 0xA5;
    for (size_t i = 0; i < len; i++) {
        c ^= buf[i];
        c = (uint8_t)((c << 1) | (c >> 7));
    }
    return c;
}

#if defined(ESP_IDF_VERSION) && ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
static void onEspNowDataSent(const esp_now_send_info_t* txInfo, esp_now_send_status_t status) {
    (void)txInfo;
    if (status == ESP_NOW_SEND_SUCCESS) espNowTxOkCount++;
}
#else
static void onEspNowDataSent(const uint8_t* macAddr, esp_now_send_status_t status) {
    (void)macAddr;
    if (status == ESP_NOW_SEND_SUCCESS) espNowTxOkCount++;
}
#endif

static void onEspNowDataRecv(const esp_now_recv_info_t* recvInfo, const uint8_t* data, int dataLen) {
    if (!recvInfo || !recvInfo->src_addr || !data) return;
    if (dataLen < 6) return;
    if (memcmp(data, SEPCS_ESPNOW_MAGIC, 4) != 0) return;
    if (data[4] != SEPCS_ESPNOW_VER) return;

    const uint8_t mType = data[5];
    if (mType == SEPCS_MSG_PING && dataLen == (int)sizeof(SepcsEspNowPing)) {
        uint8_t expected = calcSepcsEspNowChecksum(data, sizeof(SepcsEspNowPing) - 1);
        if (data[sizeof(SepcsEspNowPing) - 1] != expected) return;
        const SepcsEspNowPing* p = reinterpret_cast<const SepcsEspNowPing*>(data);
        memcpy(espNowPendingMac, recvInfo->src_addr, 6);
        espNowPendingDisp   = p->displayType;
        espNowPendingMFlags = p->masterFlags;
        espNowPingPending   = true;
    } else if (mType == SEPCS_MSG_CMD && dataLen == (int)sizeof(SepcsEspNowCmd)) {
        uint8_t expected = calcSepcsEspNowChecksum(data, sizeof(SepcsEspNowCmd) - 1);
        if (data[sizeof(SepcsEspNowCmd) - 1] != expected) return;
        const SepcsEspNowCmd* c = reinterpret_cast<const SepcsEspNowCmd*>(data);
        uint8_t ln = min<uint8_t>(c->jsonLen, 200);
        if (ln > 0 && !espNowCmdPending) {
            memcpy(espNowCmdSrcMac, recvInfo->src_addr, 6);
            memcpy(espNowCmdBuf, c->jsonBody, ln);
            espNowCmdBuf[ln] = '\0';
            espNowCmdLen = ln;
            espNowCmdPending = true;
        }
    }
}

static bool ensureEspNowPeerRegistered(const uint8_t mac[6]) {
    if (!espNowReady) return false;
    if (esp_now_is_peer_exist(mac)) return true;
    esp_now_peer_info_t peerInfo = {};
    memcpy(peerInfo.peer_addr, mac, 6);
    peerInfo.channel = 0; // 0 = luon tu dong bam theo kenh Wi-Fi hien tai cua ESP32!
    peerInfo.ifidx   = WIFI_IF_STA;
    peerInfo.encrypt = false;
    return (esp_now_add_peer(&peerInfo) == ESP_OK);
}

bool initEspNowDisplayBridge() {
    if (espNowReady) return true;
    WiFi.setSleep(false);
    esp_err_t rc = esp_now_init();
    if (rc != ESP_OK) {
        Serial.printf("[ESP-NOW] Loi khoi tao esp_now_init (rc=%d)\n", (int)rc);
        return false;
    }
    espNowReady = true;
    esp_now_register_send_cb(onEspNowDataSent);
    esp_now_register_recv_cb(onEspNowDataRecv);
    ensureEspNowPeerRegistered(ESPNOW_BROADCAST_MAC);

    uint8_t curCh = 0;
    wifi_second_chan_t secCh = WIFI_SECOND_CHAN_NONE;
    esp_wifi_get_channel(&curCh, &secCh);
    Serial.printf("[ESP-NOW SLAVE] SAN SANG ket noi 2 chieu voi ESP8266 Master | ESP32 MAC: %s | CH=%u\n",
                  WiFi.macAddress().c_str(), (unsigned)curCh);
    return true;
}

void sendEspNowDisplayStatus(bool logVerbose) {
    if (!espNowReady) return;
    updateResetSafetyTimer();

    SepcsEspNowStatus pkt = {};
    memcpy(pkt.magic, SEPCS_ESPNOW_MAGIC, 4);
    pkt.ver     = SEPCS_ESPNOW_VER;
    pkt.msgType = SEPCS_MSG_STATUS;

    uint8_t curCh = (uint8_t)WiFi.channel();
    if (curCh == 0) {
        wifi_second_chan_t secCh = WIFI_SECOND_CHAN_NONE;
        esp_wifi_get_channel(&curCh, &secCh);
    }
    pkt.wifiChannel = curCh;
    ensureSepcsIdentity();
    pkt.seq = ++sepcsDeviceSeq;
    memcpy(pkt.bootId,sepcsCommands.boot,33);
    pkt.lastCommandSeq=sepcsCommands.highest;

    uint8_t pNum = 5;
    if (activePriorityLevel.length() >= 2 && activePriorityLevel[0] == 'P' && isDigit(activePriorityLevel[1])) {
        pNum = (uint8_t)(activePriorityLevel[1] - '0');
    }
    pkt.priorityNum = pNum;

    uint8_t fCode = 0;
    if (currentFsmState == "WARNING")      fCode = 1;
    else if (currentFsmState == "TRIPPED") fCode = 2;
    else if (currentFsmState == "FAULT")   fCode = 3;
    else if (currentFsmState == "STOPPED") fCode = 4;
    pkt.fsmCode     = fCode;
    pkt.parkedCount = (uint8_t)constrain(parkedCount, 0, 4);

    #if ENABLE_LAN_EDGE_SYNC
        const bool edgeActiveNow = (camEdgePort > 0 && (millis() - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS);
    #else
        const bool edgeActiveNow = false;
    #endif

    uint8_t sFlags = 0;
    if (isEmergency)          sFlags |= (1 << 0);
    if (safeForResetNow)      sFlags |= (1 << 1);
    if (relayCurrentlyClosed) sFlags |= (1 << 2);
    if (manualBarrierOpen)    sFlags |= (1 << 3);
    if (buzzerCurrentlyOn)    sFlags |= (1 << 4);
    if (camLinkOnline)        sFlags |= (1 << 5);
    if (camOccluded)          sFlags |= (1 << 6);
    if (edgeActiveNow)        sFlags |= (1 << 7);
    pkt.systemFlags = sFlags;

    uint8_t nFlags = 0;
    if (WiFi.status() == WL_CONNECTED) nFlags |= (1 << 0);
    #if ENABLE_EMQX_MQTT
        if (mqtt.connected())          nFlags |= (1 << 1);
    #else
        if (espNowMasterMqttOk)        nFlags |= (1 << 1);
    #endif
    if (anyTempProbeActive)            nFlags |= (1 << 2);
    if (gasSensorOk) nFlags |= (1 << 3); // gasOk
    pkt.netFlags = nFlags | (uint8_t)((tripSources & 0x0F) << 4);   // ESP-NOW v3: 4 bit cao = nguon ngat P0

    pkt.maxTempX10  = anyTempProbeActive ? (int16_t)roundf(maxTempC * 10.0f) : (int16_t)-999;
    pkt.gasAdc      = (uint16_t)constrain(gasValue, 0, 4095);
    pkt.gasPct      = (uint8_t)constrain(gasPct, 0, 100);
    pkt.fanPct      = (uint8_t)constrain(effectiveFanPct, 0, 100);
    // bit0..13 = thoi gian cho reset (ms, <= 16383); bit14..15 = che do quat: 0 TU DONG, 1 tay 0%, 2 tay 80%, 3 tay 100%
    const uint16_t fanModeCode = (manualFanLevel < 0) ? 0 : (manualFanLevel == 0 ? 1 : (manualFanLevel == 80 ? 2 : 3));
    pkt.resetWaitMs = (uint16_t)(min<unsigned long>(resetWaitRemainMs, 0x3FFFUL) | (fanModeCode << 14));

    IPAddress localIp = (WiFi.status() == WL_CONNECTED) ? WiFi.localIP() : IPAddress(0, 0, 0, 0);
    pkt.ipOctets[0] = localIp[0];
    pkt.ipOctets[1] = localIp[1];
    pkt.ipOctets[2] = localIp[2];
    pkt.ipOctets[3] = localIp[3];

    IPAddress webIp(0, 0, 0, 0);
    #if ENABLE_LAN_EDGE_SYNC
    if (camEdgeIp != IPAddress(0, 0, 0, 0)) webIp = camEdgeIp;
    else if (lastHubLanIp != IPAddress(0, 0, 0, 0)) webIp = lastHubLanIp;
    #endif
    pkt.webIpOctets[0] = webIp[0];
    pkt.webIpOctets[1] = webIp[1];
    pkt.webIpOctets[2] = webIp[2];
    pkt.webIpOctets[3] = webIp[3];

    for (int i = 0; i < 4; i++) {
        uint8_t f = 0;
        if (isOccupied[i])          f |= (1 << 0);
        if (isSlotActivelyCharging(i)) f |= (1 << 1);
        if (isSlotAlignBlocked(i))  f |= (1 << 2);
        if (slotTempFault[i])       f |= (1 << 3);
        if (slotLiveTempOk[i])      f |= (1 << 4);
        if (!slotUltraFault[i])     f |= (1 << 5);
        if (isSlotOccludedBlocked(i)) f |= (1 << 6);
        if (tempProbeActive[i])     f |= (1 << 7);

        uint8_t alCode = 0;
        if (isOccupied[i] || (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])) {
            if (slotApprovedForCharge[i] || slotAlignLatched[i]) {
                alCode = 1;
            } else if (camLinkOnline && !camOccluded) {
                if (camAlignCode[i] == 2) alCode = 2;
                else if (camAlignCode[i] == 3 || !camAligned[i]) alCode = 3;
                else alCode = 1;
            } else {
                alCode = 1;
            }
        }
        uint8_t cbCode = 0;
        if (isSlotActivelyCharging(i)) cbCode = 2;
        else if (camLinkOnline && !camOccluded) {
            if (camCableCode[i] == 2 || camCableConnected[i]) cbCode = 2;
            else if (camCableCode[i] == 1) cbCode = 1;
        } else if (isOccupied[i] && slotLoadProbe[i] >= 0) {
            cbCode = (slotLoadProbe[i] == 1) ? 2 : 1;   // Khong co Camera: theo xung moi
        }
        uint8_t f2 = (uint8_t)((alCode & 0x03) | ((cbCode & 0x03) << 2));
        if (slotUltraOutOfRange[i]) f2 |= (1 << 4);
        if (slotChargeFull[i])      f2 |= (1 << 5);
        f2 |= (uint8_t)((encodeTargetSocBits(slotTargetSoc[i]) & 0x03) << 6);

        const uint32_t slotConfirmTargetMs =
            (camLinkOnline && !camOccluded && hasCamOccupiedField && camOccupied[i])
                ? PARK_FAST_DUAL_CONFIRM_MS
                : PARK_CONFIRM_MS;

        pkt.slots[i].flags            = f;
        pkt.slots[i].flags2           = f2;
        pkt.slots[i].tempX10          = slotLiveTempOk[i] ? (int16_t)roundf(slotLiveTempC[i] * 10.0f) : (int16_t)-999;
        pkt.slots[i].rorX100          = tempProbeActive[i]
                                            ? (int16_t)roundf(constrain(tempRates[i], -30.0f, 30.0f) * 100.0f)
                                            : (int16_t)0;
        if (!slotUltraFault[i] && !slotUltraOutOfRange[i] && ultraDisplayCm[i] > 0.0f && ultraDisplayCm[i] < 200.0f) {
            pkt.slots[i].distMm = (uint16_t)roundf(ultraDisplayCm[i] * 10.0f);
        } else {
            pkt.slots[i].distMm = 0xFFFF;
        }
        pkt.slots[i].confirmSec       = (uint8_t)(min((unsigned)parkConfirmSec[i], 63u) | ((slotStopReason[i] & 0x03) << 6));   // Khong tang kich thuoc goi ESP-NOW
        pkt.slots[i].confirmTargetSec = (uint8_t)(slotConfirmTargetMs / 1000UL);
        pkt.slots[i].chargePct        = (uint8_t)constrain(chargingPower[i], 0, 100);
        pkt.slots[i].socPct           = slotChargeSessionInit[i]
                                            ? (uint8_t)constrain((int)roundf(slotSocPct[i]), 0, 100)
                                            : (uint8_t)255;
    }

    pkt.checksum = calcSepcsEspNowChecksum(reinterpret_cast<const uint8_t*>(&pkt), sizeof(SepcsEspNowStatus) - 1);

    // Gui unicast toi ESP8266 Master da ghep cap + broadcast cho Master moi bat nguon
    const unsigned long now = millis();
    if (espNowPeerPaired && (now - lastEspNowPeerRxMs <= ESPNOW_PEER_TIMEOUT_MS)) {
        ensureEspNowPeerRegistered(espNowPeerMac);
        esp_now_send(espNowPeerMac, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    }
    ensureEspNowPeerRegistered(ESPNOW_BROADCAST_MAC);
    esp_err_t rc = esp_now_send(ESPNOW_BROADCAST_MAC, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    if (rc == ESP_OK) espNowTxCount++;
    lastEspNowPushMs = now;

    if (logVerbose) {
        Serial.printf("[ESP-NOW SLAVE] TX seq=%lu CH=%u P%u parked=%u G=%u%% master=%s(Web:%s) tx=%lu ok=%lu ping=%lu cmd=%lu\n",
                      (unsigned long)pkt.seq, (unsigned)pkt.wifiChannel, (unsigned)pkt.priorityNum,
                      (unsigned)pkt.parkedCount, (unsigned)pkt.gasPct,
                      espNowPeerPaired ? "YES" : "NO", espNowMasterMqttOk ? "OK" : "OFF",
                      (unsigned long)espNowTxCount, (unsigned long)espNowTxOkCount,
                      (unsigned long)espNowRxPingCount, (unsigned long)espNowRxCmdCount);
    }
}

void serviceEspNowDisplayBridge() {
    if (!espNowReady) return;
    const unsigned long now = millis();

    // 1. Thuc thi ngay lenh dieu khien tu Web do ESP8266 Master chuyen xuong qua ESP-NOW!
    if (espNowCmdPending) {
        String cmdStr = String(espNowCmdBuf);
        uint8_t srcMac[6];
        memcpy(srcMac, espNowCmdSrcMac, 6);
        espNowCmdPending = false;
        espNowRxCmdCount++;
        memcpy(espNowPeerMac, srcMac, 6);
        espNowPeerPaired = true;
        lastEspNowPeerRxMs = now;
        ensureEspNowPeerRegistered(espNowPeerMac);

        Serial.printf("\n[SLAVE <- MASTER CMD] %s\n", cmdStr.c_str());
        applyControlJson(cmdStr, false);
        sendEspNowDisplayStatus(false);
        return;
    }

    // 2. Nhan PING tu ESP8266 Master -> ghep cap tu dong & phan hoi tuc thi!
    if (espNowPingPending) {
        espNowPingPending = false;
        uint8_t srcMac[6];
        memcpy(srcMac, espNowPendingMac, 6);
        uint8_t dispType = espNowPendingDisp;
        uint8_t mFlags   = espNowPendingMFlags;
        espNowRxPingCount++;

        const bool isNewPeer = (!espNowPeerPaired || memcmp(espNowPeerMac, srcMac, 6) != 0);
        memcpy(espNowPeerMac, srcMac, 6);
        espNowPeerPaired   = true;
        espNowPeerDispType = dispType;
        espNowMasterMqttOk = (mFlags & (1 << 1)) != 0;
        lastEspNowPeerRxMs = now;
        ensureEspNowPeerRegistered(espNowPeerMac);

        if (isNewPeer) {
            uint8_t curCh = (uint8_t)WiFi.channel();
            Serial.printf("\n[ESP-NOW SLAVE] DA GHEP CAP ESP8266 MASTER! MAC=%02X:%02X:%02X:%02X:%02X:%02X | CH=%u | Web=%s\n",
                          srcMac[0], srcMac[1], srcMac[2], srcMac[3], srcMac[4], srcMac[5],
                          (unsigned)curCh, espNowMasterMqttOk ? "OK" : "CHO");
        }
        sendEspNowDisplayStatus(false);
        return;
    }

    if (now - lastEspNowPushMs >= ESPNOW_PUSH_INTERVAL_MS) {
        sendEspNowDisplayStatus(false);
    }
}
#endif

void publishStatusNow() {
    String mqttPayload = buildStatusJson(false);
    #if ENABLE_LAN_EDGE_SYNC
    String udpPayload = buildStatusJson(true);
    pushLanEventToPeers(udpPayload);
    #endif
    #if ENABLE_ESPNOW_DISPLAY
    sendEspNowDisplayStatus(false);
    #endif
    #if ENABLE_EMQX_MQTT
    if (mqtt.connected()) {
        String topic = String(MQTT_PREFIX) + "/status";
        if (!mqtt.publish(topic.c_str(), mqttPayload.c_str(), true)) {
            static unsigned long lastMqttWarnMs = 0;
            if (millis() - lastMqttWarnMs > 10000UL) {
                lastMqttWarnMs = millis();
                Serial.printf("[MQTT][CANH BAO] Khong gui duoc ban tin trang thai %u byte (bo dem %u)\n",
                              (unsigned)mqttPayload.length(), MQTT_BUFFER_BYTES);
            }
        }
    }
    #endif
    lastEventSig = computeEventSignature();
}

int findJsonValueStart(const String& body, const char* key) {
    String needle = String("\"") + key + "\"";
    int from = 0;
    const int nLen = (int)body.length();
    while (from < nLen) {
        int idx = body.indexOf(needle, from);
        if (idx < 0) return -1;
        int p = idx + (int)needle.length();
        while (p < nLen && (body[p] == ' ' || body[p] == '\t' || body[p] == '\r' || body[p] == '\n')) p++;
        if (p < nLen && body[p] == ':') {
            p++;
            while (p < nLen && (body[p] == ' ' || body[p] == '\t' || body[p] == '\r' || body[p] == '\n')) p++;
            return p;
        }
        from = idx + (int)needle.length();
    }
    return -1;
}

bool parseJsonStringField(const String& body, const char* key, String& outVal) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '"') return false;
    p++;
    String res = "";
    while (p < nLen && body[p] != '"') {
        if (body[p] == '\\' && (p + 1) < nLen) p++;
        res += body[p++];
    }
    if (p >= nLen || body[p] != '"') return false;
    outVal = res;
    return true;
}

bool parseJsonIntField(const String& body, const char* key, int& outVal) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen) return false;
    bool neg = false;
    if (body[p] == '-') {
        neg = true;
        p++;
    }
    if (p >= nLen || !isDigit(body[p])) return false;
    long val = 0;
    while (p < nLen && isDigit(body[p])) {
        val = val * 10L + (body[p] - '0');
        p++;
    }
    outVal = (int)(neg ? -val : val);
    return true;
}

bool parseJsonBoolField(const String& body, const char* key, bool& outVal) {
    int p = findJsonValueStart(body, key);
    if (p < 0) return false;
    if (body.startsWith("true", p))  { outVal = true;  return true; }
    if (body.startsWith("false", p)) { outVal = false; return true; }
    return false;
}

bool parseBitArray4(const String& body, const char* key, bool out[4]) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '[') return false;
    p++;
    int s = 0;
    while (p < nLen && body[p] != ']' && s < 4) {
        if (body[p] == '1') {
            out[s++] = true;
        } else if (body[p] == '0') {
            out[s++] = false;
        } else if (body.startsWith("true", p)) {
            out[s++] = true;
            p += 3;
        } else if (body.startsWith("false", p)) {
            out[s++] = false;
            p += 4;
        }
        p++;
    }
    return (s == 4);
}

bool parseUintArray4(const String& body, const char* key, uint8_t out[4]) {
    int p = findJsonValueStart(body, key);
    const int nLen = (int)body.length();
    if (p < 0 || p >= nLen || body[p] != '[') return false;
    p++;
    int s = 0;
    while (p < nLen && body[p] != ']' && s < 4) {
        while (p < nLen && !isDigit(body[p]) && body[p] != ']') p++;
        if (p >= nLen || body[p] == ']') break;
        unsigned int val = 0;
        while (p < nLen && isDigit(body[p])) {
            val = val * 10U + (unsigned int)(body[p] - '0');
            p++;
        }
        out[s++] = (uint8_t)min(val, 255U);
    }
    return (s == 4);
}

int parseSlotIndexFromJson(const String& body) {
    String sid = "";
    if (!parseJsonStringField(body, "slotId", sid)) {
        if (!parseJsonStringField(body, "slot", sid)) return -1;
    }
    sid.trim();
    sid.toUpperCase();
    if (sid == "A01" || sid == "S1") return 0;
    if (sid == "A02" || sid == "S2") return 1;
    if (sid == "A03" || sid == "S3") return 2;
    if (sid == "A04" || sid == "S4") return 3;
    return -1;
}

void sepcsPublishCommandAck(const String& id, uint64_t seq, const char* status) {
    ensureSepcsIdentity();
    char ack[201];
    snprintf(ack, sizeof(ack), "{\"protocolVersion\":3,\"commandId\":\"%s\",\"deviceBootId\":\"%s\",\"commandSeq\":%llu,\"status\":\"%s\"}", id.c_str(), sepcsCommands.boot, (unsigned long long)seq, status);
    #if ENABLE_EMQX_MQTT
    if (mqtt.connected()) mqtt.publish((String(MQTT_PREFIX) + "/ack").c_str(), ack, false);
    #endif
    #if ENABLE_ESPNOW_DISPLAY
    if (espNowReady && espNowPeerPaired) {
        SepcsEspNowCmd frame = {};
        memcpy(frame.magic, SEPCS_ESPNOW_MAGIC, 4); frame.ver=SEPCS_ESPNOW_VER; frame.msgType=0x04;
        frame.jsonLen=(uint8_t)strlen(ack); memcpy(frame.jsonBody, ack, frame.jsonLen);
        frame.checksum=calcSepcsEspNowChecksum(reinterpret_cast<const uint8_t*>(&frame), sizeof(frame)-1);
        esp_now_send(espNowPeerMac, reinterpret_cast<uint8_t*>(&frame), sizeof(frame));
        ensureEspNowPeerRegistered(ESPNOW_BROADCAST_MAC);
        esp_now_send(ESPNOW_BROADCAST_MAC, reinterpret_cast<uint8_t*>(&frame), sizeof(frame));
    }
    #endif
}
bool sepcsBeforeCommand(const String& body) {
    String id, target;
    const bool queryOnly=parseJsonStringField(body,"ackRequest",id);
    if (!queryOnly && !parseJsonStringField(body, "commandId", id)) return true;
    ensureSepcsIdentity(); parseJsonStringField(body, "targetBootId", target);
    int pos=findJsonValueStart(body, "commandSeq");
    uint64_t seq=pos>=0?strtoull(body.c_str()+pos, nullptr, 10):0;
    auto result=sepcsCommands.check(id.c_str(), target.c_str(), seq);
    if (result==SepcsCommandProtocol::NEW_COMMAND) return !queryOnly;
    if (result!=SepcsCommandProtocol::INVALID_COMMAND) sepcsPublishCommandAck(id,seq,
        result==SepcsCommandProtocol::DUPLICATE?"PROCESSED":result==SepcsCommandProtocol::BOOT_MISMATCH?"BOOT_MISMATCH":"STALE_COMMAND");
    return false;
}
void sepcsAfterCommand(const String& body) {
    String id; if (!parseJsonStringField(body, "commandId", id)) return;
    int pos=findJsonValueStart(body, "commandSeq"); uint64_t seq=pos>=0?strtoull(body.c_str()+pos,nullptr,10):0;
    sepcsCommands.remember(id.c_str(),seq); sepcsPublishCommandAck(id,seq,"PROCESSED");
}

void applyControlJson(const String& body, bool alsoPublishMqtt) {
    if (!sepcsBeforeCommand(body)) return;
    updateResetSafetyTimer();

    #if ENABLE_LAN_EDGE_SYNC
    int seqParsed = 0;
    if (parseJsonIntField(body, "syncSeq", seqParsed) && seqParsed > 0) {
        lastSyncSeq = (uint32_t)seqParsed;
    }
    #endif

    // 1. Lenh PCCC khan cap (P0) / Reset -> Arm (P1)
    String actionVal = "";
    if (parseJsonStringField(body, "action", actionVal)) {
        actionVal.trim();
        actionVal.toLowerCase();
        if (actionVal == "emergency") {
            manualEmergency = true;
            tripSources |= TRIP_MANUAL;
            systemStopped = false;
            safeBelowSinceMs = 0;
            safeForResetNow = false;
            resetWaitRemainMs = SAFE_STABLE_MS;
            Serial.println("\n>> [EMQX][P0]: Kich hoat NGAT KHAN PCCC tu xa!");
        } else if (actionVal == "reset") {
            if (safeForResetNow) {
                p0SafetyLatched = false;
                manualEmergency = false;
                camPcccAlarm = false;
                tripSources = 0;
                systemStopped = true;
                manualBuzzerOn = false;
                manualFanLevel = -1;
                for (int i = 0; i < 4; i++) {
                    slotTempFault[i] = false;
                    tempBadStreak[i] = 0;
                    tempGoodStreak[i] = 0;
                }
                Serial.println("\n>> [EMQX][P1]: Da RESET khoa khan cap -> Cho lenh Kich hoat (Arm).");
            } else {
                Serial.printf("\n[EMQX][P0]: TU CHOI RESET! Can an toan (<40C & <40%% khi) lien tuc du 15s (con %lu ms)!\n", resetWaitRemainMs);
            }
        } else if (actionVal == "arm") {
            if (!sensorEmergency && !p0SafetyLatched && !manualEmergency && !camPcccAlarm) {
                systemStopped = false;
                manualBuzzerOn = false;
                manualFanLevel = -1;
                Serial.println("\n>> [EMQX][P1->P5]: Da KICH HOAT LAI (ARM) he thong sac.");
            }
        }
    }

    // 6 (som). Doc camPccc & 5 co Camera truoc khi xu ly Barie/Coi de dong bo P0 trong cung 1 goi JSON
    const bool hasCamPacket = (
        findJsonValueStart(body, "camCable") >= 0 ||
        findJsonValueStart(body, "camOccupied") >= 0 ||
        findJsonValueStart(body, "camCableCode") >= 0 ||
        findJsonValueStart(body, "camAlignCode") >= 0 ||
        findJsonValueStart(body, "camOccluded") >= 0 ||
        findJsonValueStart(body, "camPccc") >= 0
    );
    if (hasCamPacket) {
        camLinkOnline = true;
        lastCamSyncMs = millis();

        bool parsedOccFlag = false;
        if (parseJsonBoolField(body, "camOccluded", parsedOccFlag)) {
            camOccluded = parsedOccFlag;
        } else if (findJsonValueStart(body, "camOccupied") >= 0 || findJsonValueStart(body, "camCable") >= 0) {
            camOccluded = false;
        }

        if (!camOccluded) {
            if (parseBitArray4(body, "camOccupied", camOccupied)) {
                hasCamOccupiedField = true;
            }
            if (parseBitArray4(body, "camCable", camCableConnected)) {
                for (int i = 0; i < 4; i++) {
                    camCableCode[i] = camCableConnected[i] ? 2 : 0;
                }
            }
            if (parseUintArray4(body, "camCableCode", camCableCode)) {
                for (int i = 0; i < 4; i++) {
                    camCableConnected[i] = (camCableCode[i] == 2);
                }
            }
            if (parseBitArray4(body, "camAligned", camAligned)) {
                for (int i = 0; i < 4; i++) {
                    camAlignCode[i] = camAligned[i] ? (camOccupied[i] ? 1 : 0) : 3;
                }
            }
            if (parseUintArray4(body, "camAlignCode", camAlignCode)) {
                for (int i = 0; i < 4; i++) {
                    camAligned[i] = (camAlignCode[i] != 2 && camAlignCode[i] != 3);
                }
            }
        }

        bool parsedPccc = false;
        if (parseJsonBoolField(body, "camPccc", parsedPccc)) {
            camPcccAlarm = parsedPccc;
        } else if (findJsonValueStart(body, "camOccupied") >= 0 || findJsonValueStart(body, "camCable") >= 0) {
            camPcccAlarm = false;
        }
        if (camPcccAlarm) {
            manualEmergency = true;
            tripSources |= TRIP_CAMERA;
            safeBelowSinceMs = 0;
            safeForResetNow = false;
            resetWaitRemainMs = SAFE_STABLE_MS;
        }
    }

    const bool emergencyNow = (sensorEmergency || p0SafetyLatched || manualEmergency || camPcccAlarm);

    // 2. Dieu khien Barie tu Web SEPCS hoac Auto-Barrier Camera_Vision (uu tien lenh tay Web 20s)
    String gateModeVal = "";
    if (parseJsonStringField(body, "gateMode", gateModeVal) && gateModeVal.equalsIgnoreCase("AUTO")) {
        manualGateOverrideActive = false;
    }
    String srcVal = "";
    parseJsonStringField(body, "source", srcVal);
    const bool isAutoBarrierCmd = srcVal.equalsIgnoreCase("camera-auto-barrier");

    if (manualGateOverrideActive && (millis() - manualGateOverrideStartMs) >= 20000UL) {
        manualGateOverrideActive = false;
    }

    String gateVal = "";
    if (parseJsonStringField(body, "gate", gateVal)) {
        gateVal.trim();
        gateVal.toUpperCase();
        if (isAutoBarrierCmd && manualGateOverrideActive) {
            Serial.println("\n[BARIE][P4]: Dang uu tien lenh tay Web (20s) -> bo qua auto-barrier.");
        } else if (gateVal == "OPEN") {
            if (emergencyNow) {
                Serial.println("\n[EMQX][P0]: Dang co chay! Barie bi KHOA CUONG BUC (Mo thoat hiem)!");
            } else {
                manualBarrierOpen = true;
                servoManualPulseOverride = false;
                if (isAutoBarrierCmd) {
                    lastAutoBarrierOpenMs = millis();
                } else {
                    manualGateOverrideStartMs = millis();
                    manualGateOverrideActive = true;
                }
                Serial.printf("\n>> [%s][P4]: Da MO Barie (%u us).\n", isAutoBarrierCmd ? "EDGE-CAM" : "EMQX", (unsigned)SERVO_OPEN_US);
            }
        } else if (gateVal == "CLOSED") {
            if (emergencyNow) {
                Serial.println("\n[EMQX][P0]: TU CHOI! Dang co chay, khong duoc dong Barie!");
            } else if (isAutoBarrierCmd && manualBarrierOpen && lastAutoBarrierOpenMs > 0 &&
                       (millis() - lastAutoBarrierOpenMs) < AUTO_BARRIER_MIN_OPEN_MS) {
                Serial.println("\n[BARIE][ANTI-CHATTER]: Giu MO an toan toi thieu 0.9s -> cho nhip tiep theo.");
            } else {
                manualBarrierOpen = false;
                servoManualPulseOverride = false;
                if (!isAutoBarrierCmd) {
                    manualGateOverrideStartMs = millis();
                    manualGateOverrideActive = true;
                }
                Serial.printf("\n>> [%s][P4]: Da DONG Barie (%u us).\n", isAutoBarrierCmd ? "EDGE-CAM" : "EMQX", (unsigned)SERVO_CLOSED_US);
            }
        }
    }

    // 3. Dieu khien Quat PWM 3 che do tu Web SEPCS: Tat (0%) / Yeu (80%) / Manh (100%)
    int fanLvl = 0;
    if (parseJsonIntField(body, "fanLevel", fanLvl)) {
        if (fanLvl == -1 || fanLvl == 0 || fanLvl == 80 || fanLvl == 100) {
            manualFanLevel = fanLvl;
            manualFanOverrideP3 = false;
        }
    }
    String fanModeVal = "";
    if (parseJsonStringField(body, "fanMode", fanModeVal) && fanModeVal.equalsIgnoreCase("AUTO")) {
        manualFanLevel = -1;
    }

    // 3b. Relay tong D22 Bat/Tat thong thuong tu Web SEPCS (ON / OFF / AUTO) - khong kich P0
    String relayModeVal = "";
    if (parseJsonStringField(body, "relayMode", relayModeVal)) {
        relayModeVal.trim();
        relayModeVal.toUpperCase();
        if (relayModeVal == "ON")        manualRelayMode = 1;
        else if (relayModeVal == "OFF")  manualRelayMode = 0;
        else if (relayModeVal == "AUTO") manualRelayMode = -1;
        Serial.printf("\n>> [RELAY D%u]: Che do %s (tu Web)\n", PIN_MASTER_RELAY, relayModeVal.c_str());
    }

    // 4. Dieu khien Coi bao tu Web SEPCS
    String buzzerVal = "";
    if (parseJsonStringField(body, "buzzer", buzzerVal)) {
        buzzerVal.trim();
        buzzerVal.toUpperCase();
        if (buzzerVal == "ON") {
            manualBuzzerOn = true;
        } else if (buzzerVal == "OFF" && !emergencyNow) {
            manualBuzzerOn = false;
        }
    }

    // 5. Bat/tat trang thai cho phep sac rieng tung o A01..A04 (khong xoa loi phan cung P1 tu xa!)
    int slotIdx = parseSlotIndexFromJson(body);
    String pillarVal = "";
    if (slotIdx >= 0 && parseJsonStringField(body, "pillarState", pillarVal)) {
        pillarVal.trim();
        pillarVal.toUpperCase();
        if (pillarVal == "STOP") {
            slotChargeAllowed[slotIdx] = false;
            slotApprovedForCharge[slotIdx] = false;
            slotRampElapsedMs[slotIdx] = 0;
            Serial.printf("\n>> [EMQX][P4]: Tam DUNG sac o %s.\n", SLOT_IDS[slotIdx]);
        } else if (pillarVal == "CHARGING") {
            slotChargeAllowed[slotIdx] = true;
            if (slotChargeFull[slotIdx]) {
                slotChargeFull[slotIdx] = false;
                slotRampElapsedMs[slotIdx] = 0;
                if (slotSocPct[slotIdx] >= (float)(slotTargetSoc[slotIdx] - 1)) slotSocPct[slotIdx] = RANDOM_START_SOC ? randomStartSoc(slotIdx) : SOC_START_PCT;
            }
            Serial.printf("\n>> [EMQX][P4]: Cho phep SAC o %s.\n", SLOT_IDS[slotIdx]);
        }
    }

    int targetSocVal = 0;
    if (slotIdx >= 0 && parseJsonIntField(body, "targetSoc", targetSocVal)) {
        if (targetSocVal == 80 || targetSocVal == 90 || targetSocVal == 100) {
            slotTargetSoc[slotIdx] = (uint8_t)targetSocVal;
            if (slotChargeSessionInit[slotIdx]) {
                if (slotSocPct[slotIdx] >= (float)targetSocVal) {
                    slotChargeFull[slotIdx] = true;
                    slotApprovedForCharge[slotIdx] = false;
                    slotRampElapsedMs[slotIdx] = 0;
                } else if (slotChargeFull[slotIdx]) {
                    slotChargeFull[slotIdx] = false;
                    slotRampElapsedMs[slotIdx] = 0;
                }
            }
            Serial.printf("\n>> [EMQX][P4]: Dat moc sac o %s = %d%%.\n", SLOT_IDS[slotIdx], targetSocVal);
        }
    }

    String webUrlVal = "";
    if (parseJsonStringField(body, "webUrl", webUrlVal)) {
        webUrlVal.trim();
        if (webUrlVal.length() >= 8 && webUrlVal.length() < sizeof(webPortalUrlOverride)) {
            snprintf(webPortalUrlOverride, sizeof(webPortalUrlOverride), "%s", webUrlVal.c_str());
        }
    }

    applyOutputs();
    if (alsoPublishMqtt) {
        publishStatusNow();
    } else {
        lastEventSig = computeEventSignature();
    }
    sepcsAfterCommand(body);
}

#if ENABLE_LAN_EDGE_SYNC
IPAddress getLanBroadcastIp() {
    uint32_t ip   = (uint32_t)WiFi.localIP();
    uint32_t mask = (uint32_t)WiFi.subnetMask();
    if (ip == 0 || mask == 0) return IPAddress(255, 255, 255, 255);
    return IPAddress(ip | ~mask);
}

void broadcastEspEdgeBeacon(bool force) {
    if (!lanUdpStarted || WiFi.status() != WL_CONNECTED) return;
    const unsigned long now = millis();
    const bool camEdgeFresh = (camEdgePort > 0 && (now - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS);
    if (!force && camEdgeFresh) return;
    if (!force && (now - lastEdgeBeaconMs) < EDGE_BEACON_INTERVAL_MS) return;
    lastEdgeBeaconMs = now;

    String beacon;
    beacon.reserve(220);
    beacon += "{\"type\":\"SEPCS_ESP_BEACON\",\"board\":\"ESP32\",\"profile\":\"ESP32_REAL_BOARD\",";
    beacon += "\"localIp\":\"" + WiFi.localIP().toString() + "\",";
    beacon += "\"lanPort\":" + String(LAN_UDP_PORT) + ",";
    beacon += "\"state\":\"" + currentFsmState + "\",";
    beacon += "\"priorityLevel\":\"" + activePriorityLevel + "\",";
    beacon += "\"camFusion\":" + String(camLinkOnline ? "true" : "false") + "}";

    IPAddress subBcast = getLanBroadcastIp();
    sendLanStatusTo(subBcast, CAM_DISCOVERY_PORT, beacon);
    IPAddress globalBcast(255, 255, 255, 255);
    if (subBcast != globalBcast) {
        sendLanStatusTo(globalBcast, CAM_DISCOVERY_PORT, beacon);
    }
}

void ensureLanUdpStarted() {
    if (WiFi.status() != WL_CONNECTED) {
        if (lanUdpStarted) {
            lanUdp.stop();
            lanUdpStarted = false;
            camEdgePort = 0;
            lastHubLanPort = 0;
        }
        return;
    }
    if (!lanUdpStarted) {
        WiFi.setSleep(false); // Tat che do ngu Wi-Fi de giam do tre UDP LAN tu ~150ms xuong ~3-8ms!
        if (lanUdp.begin(LAN_UDP_PORT)) {
            lanUdpStarted = true;
            Serial.printf("[LAN-EDGE] San sang bat tay truc tiep Camera_Vision <-> ESP32 tai UDP %s:%u\n",
                          WiFi.localIP().toString().c_str(), LAN_UDP_PORT);
            broadcastEspEdgeBeacon(true);
        }
    }
}

void handleLanUdpPackets() {
    if (!lanUdpStarted) return;
    int pktSize = lanUdp.parsePacket();
    while (pktSize > 0) {
        String msg;
        msg.reserve(pktSize + 1);
        while (lanUdp.available()) {
            msg += static_cast<char>(lanUdp.read());
        }
        IPAddress remoteIp = lanUdp.remoteIP();
        uint16_t remotePort = lanUdp.remotePort();
        const unsigned long rxNow = millis();

        String pktType = "";
        String pktFrom = "";
        parseJsonStringField(msg, "type", pktType);
        parseJsonStringField(msg, "from", pktFrom);
        pktType.toUpperCase();
        pktFrom.toLowerCase();

        const bool fromCameraEdge = (
            pktFrom == "camera_vision" ||
            pktType == "SEPCS_EDGE_HELLO" ||
            pktType == "SEPCS_EDGE_SYNC" ||
            pktType == "SEPCS_EDGE_PING"
        );
        if (remotePort > 0) {
            if (fromCameraEdge) {
                const bool peerChanged = (camEdgeIp != remoteIp || camEdgePort != remotePort);
                camEdgeIp = remoteIp;
                camEdgePort = remotePort;
                lastCamEdgeRxMs = rxNow;
                lastEdgePeerRole = "camera_vision";
                if (peerChanged) {
                    Serial.printf("\n[LAN-EDGE] Da ghep cap truc tiep Camera_Vision tai %s:%u!\n",
                                  remoteIp.toString().c_str(), remotePort);
                }
            } else {
                lastHubLanIp = remoteIp;
                lastHubLanPort = remotePort;
                lastHubLanRxMs = rxNow;
                if (camEdgePort == 0) lastEdgePeerRole = "cloud_hub";
            }
        }

        if (pktType == "SEPCS_EDGE_HELLO" || pktType == "SEPCS_EDGE_PING") {
            int seqParsed = 0;
            if (parseJsonIntField(msg, "syncSeq", seqParsed) && seqParsed > 0) {
                lastSyncSeq = (uint32_t)seqParsed;
            }
            sendLanStatusTo(remoteIp, remotePort, buildStatusJson(true));
        } else {
            // 1) Bat tay nhanh tai bien: cap nhat Camera/Barie -> applyOutputs() -> tra ngay ACK UDP (<10ms)!
            String prevSig = lastEventSig;
            applyControlJson(msg, false);
            String udpAckJson = buildStatusJson(true);
            sendLanStatusTo(remoteIp, remotePort, udpAckJson);

            #if ENABLE_ESPNOW_DISPLAY
            if (computeEventSignature() != prevSig) {
                sendEspNowDisplayStatus(false);
            }
            #endif

            // 2) ESP32 chu dong day ngay trang thai da hop nhat len EMQX -> Web neu co thay doi (0ms cho 1s!)
            #if ENABLE_EMQX_MQTT
            String curSig = computeEventSignature();
            if (mqtt.connected() && curSig != prevSig) {
                String topic = String(MQTT_PREFIX) + "/status";
                String mqttAckJson = buildStatusJson(false);
                mqtt.publish(topic.c_str(), mqttAckJson.c_str(), true);
                lastMqttPubMs = millis();
            }
            #endif
        }
        pktSize = lanUdp.parsePacket();
    }
}
#endif

void ensureWifiConnected() {
    const unsigned long now = millis();
    if (strcmp(WIFI_SSID, "TEN_WIFI_CUA_BAN") == 0) return;
    if (WiFi.status() == WL_CONNECTED) return;
    if (now - lastWifiTryMs < 10000UL) return;
    lastWifiTryMs = now;
    const char* trySsid = WIFI_SSID;
    const char* tryPass = WIFI_PASS;
    for (uint8_t step = 1; step <= WIFI_PROFILE_COUNT; step++) {
        uint8_t cand = (uint8_t)((activeWifiSlot + step) % WIFI_PROFILE_COUNT);
        if (getWifiProfile(cand, trySsid, tryPass)) {
            activeWifiSlot = cand;
            break;
        }
    }
    Serial.printf("[WIFI SLAVE] Dang ket noi lai %s...\n", trySsid);
    WiFi.disconnect(false, false);
    delay(60);
    if (strlen(tryPass) > 0) WiFi.begin(trySsid, tryPass);
    else                     WiFi.begin(trySsid);
}

#if ENABLE_EMQX_MQTT
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
    String msg;
    msg.reserve(length + 1);
    for (unsigned int i = 0; i < length; i++) msg += static_cast<char>(payload[i]);
    Serial.printf("\n[EMQX RX] %s -> %s\n", topic, msg.c_str());
    applyControlJson(msg);
}

void ensureWifiAndMqtt() {
    ensureWifiConnected();
    if (WiFi.status() != WL_CONNECTED) return;

    const unsigned long now = millis();
    if (mqtt.connected()) return;
    if (strlen(MQTT_HOST) < 5 || strncmp(MQTT_PASS, "YOUR_", 5) == 0) return;
    if (now - lastMqttTryMs < MQTT_RETRY_MS) return;
    lastMqttTryMs = now;

    String cid      = "sepcs-board-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFFFF), HEX);
    String lwtTopic = String(MQTT_PREFIX) + "/lwt";
    String ctlTopic = String(MQTT_PREFIX) + "/control";

    Serial.printf("[EMQX] Ket noi %s:%u (%s)... ", MQTT_HOST, MQTT_PORT, cid.c_str());
    if (mqtt.connect(cid.c_str(), MQTT_USER, MQTT_PASS, lwtTopic.c_str(), 1, true, "offline")) {
        Serial.println("THANH CONG!");
        mqtt.publish(lwtTopic.c_str(), "online", true);
        mqtt.subscribe(ctlTopic.c_str(), 1);
        publishStatusNow();
    } else {
        Serial.printf("THAT BAI (rc=%d)\n", mqtt.state());
    }
}
#endif

