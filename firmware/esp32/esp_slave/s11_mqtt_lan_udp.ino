// 11. EMQX CLOUD MQTT & LAN UDP EDGE HANDSHAKE
String computeEventSignature() {
    String sig = currentFsmState + "|" + activePriorityLevel + "|" +
                 String(relayCurrentlyClosed ? 1 : 0) + "|" +
                 String(manualBarrierOpen ? 1 : 0) + "|" +
                 String(effectiveFanPct) + "|" + String(buzzerCurrentlyOn ? 1 : 0) + "|" +
                 String(camLinkOnline ? 1 : 0) + String(camOccluded ? 1 : 0) + "|";
    for (int i = 0; i < 4; i++) {
        sig += String(isOccupied[i] ? 1 : 0);
        sig += String(isSlotActivelyCharging(i) ? 1 : 0);
        sig += String(slotChargeFull[i] ? 1 : 0);
        sig += String(encodeTargetSocBits(slotTargetSoc[i]));
        sig += String(slotTempFault[i] ? 1 : 0);
        sig += String(camAlignCode[i]);
        sig += String(camCableCode[i]);
    }
    return sig;
}

#if ENABLE_LAN_EDGE_SYNC
// Ban tin > UDP_STATUS_MAX_BYTES: WiFiUDP chi co bo dem 1460 byte (se cat JSON) -> gui thang qua socket lwIP,
// lwIP tu chia manh IP (IP_FRAG) va may tinh tu ghep lai (Camera/Hub doc toi 4096 / 65535 byte).
static int lanBigFd = -1;
bool sendUdpLarge(const IPAddress& dstIp, uint16_t dstPort, const uint8_t* data, size_t len) {
    if (lanBigFd < 0) lanBigFd = lwip_socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (lanBigFd < 0) return false;
    struct sockaddr_in to = {};
    to.sin_family = AF_INET;
    to.sin_port = htons(dstPort);
    to.sin_addr.s_addr = (uint32_t)dstIp;
    const int n = lwip_sendto(lanBigFd, data, len, 0, (struct sockaddr*)&to, sizeof(to));
    if (n == (int)len) { udpFragSentCount++; return true; }
    return false;
}

void sendLanStatusTo(const IPAddress& dstIp, uint16_t dstPort, const String& payload) {
    if (!lanUdpStarted || dstPort == 0 || dstIp == IPAddress(0, 0, 0, 0)) return;
    if (payload.length() > UDP_STATUS_MAX_BYTES &&
        sendUdpLarge(dstIp, dstPort, reinterpret_cast<const uint8_t*>(payload.c_str()), payload.length())) return;
    lanUdp.beginPacket(dstIp, dstPort);
    lanUdp.write(reinterpret_cast<const uint8_t*>(payload.c_str()), payload.length());
    lanUdp.endPacket();
}

void pushLanEventToPeers(const String& payload) {
    if (!lanUdpStarted) return;
    const unsigned long now = millis();
    const bool camOk = (camEdgePort > 0 && (now - lastCamEdgeRxMs) <= EDGE_PEER_TIMEOUT_MS);
    const bool hubOk = (lastHubLanPort > 0 && (now - lastHubLanRxMs) <= EDGE_PEER_TIMEOUT_MS);
    if (camOk) {
        sendLanStatusTo(camEdgeIp, camEdgePort, payload);
    }
    if (hubOk && (!camOk || lastHubLanIp != camEdgeIp || lastHubLanPort != camEdgePort)) {
        sendLanStatusTo(lastHubLanIp, lastHubLanPort, payload);
    }
}
#endif

