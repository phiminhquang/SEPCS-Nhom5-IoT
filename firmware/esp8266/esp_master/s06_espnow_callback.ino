// 6. CALLBACK ESP-NOW
void onEspNowDataSent(uint8_t* macAddr, uint8_t sendStatus) {
    if (sendStatus == 0) {
        txOkCount++;
        if (macAddr && espNowLocked && memcmp(macAddr, esp32PeerMac, 6) == 0) {
            unicastPeerVerified = true;
        }
    } else {
        txFailCount++;
        if (macAddr && espNowLocked && memcmp(macAddr, esp32PeerMac, 6) == 0) {
            unicastPeerVerified = false;
        }
    }
}

char sepcsAckQueue[4][201] = {};
volatile uint8_t sepcsAckHead=0,sepcsAckTail=0,sepcsAckCount=0;
void publishSepcsQueuedAck() {
    if(!sepcsAckCount||!mqtt.connected())return;
    if(mqtt.publish((String(MQTT_PREFIX)+"/ack").c_str(),sepcsAckQueue[sepcsAckHead],false)){
        noInterrupts();sepcsAckHead=(sepcsAckHead+1)%4;sepcsAckCount--;interrupts();
    }
}
void onEspNowDataRecv(uint8_t* macAddr, uint8_t* incomingData, uint8_t len) {
    if (!macAddr || !incomingData) return;
    if(len==sizeof(SepcsEspNowCmd) && !memcmp(incomingData,SEPCS_ESPNOW_MAGIC,4) && incomingData[4]==SEPCS_ESPNOW_VER && incomingData[5]==0x04){
        if(!espNowLocked || memcmp(macAddr,esp32PeerMac,6) || sepcsAckCount>=4)return;
        if(incomingData[len-1]!=calcSepcsEspNowChecksum(incomingData,len-1))return;
        SepcsEspNowCmd ack;memcpy(&ack,incomingData,sizeof(ack));if(!ack.jsonLen||ack.jsonLen>200)return;
        memcpy(sepcsAckQueue[sepcsAckTail],ack.jsonBody,ack.jsonLen);sepcsAckQueue[sepcsAckTail][ack.jsonLen]=0;
        sepcsAckTail=(sepcsAckTail+1)%4;sepcsAckCount++;return;
    }

    if (len != sizeof(SepcsEspNowStatus)) {
        rxBadCount++;
        return;
    }
    if (memcmp(incomingData, SEPCS_ESPNOW_MAGIC, 4) != 0) return;
    if (incomingData[4] != SEPCS_ESPNOW_VER || incomingData[5] != SEPCS_MSG_STATUS) return;

    uint8_t expectedCrc = calcSepcsEspNowChecksum(incomingData, sizeof(SepcsEspNowStatus) - 1);
    if (incomingData[sizeof(SepcsEspNowStatus) - 1] != expectedCrc) {
        rxBadCount++;
        return;
    }

    if(incomingData[offsetof(SepcsEspNowStatus,bootId)+32]!=0)return;
    memcpy(&rxStagingPkt, incomingData, sizeof(SepcsEspNowStatus));
    memcpy(rxStagingMac, macAddr, 6);
    rxPacketPending = true;
}

