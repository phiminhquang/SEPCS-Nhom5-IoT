#include "wifi_profiles.h"
#include <string.h>

#if defined(__has_include)
#if __has_include("../Secrets.h")
#include "../Secrets.h"
#endif
#endif
#ifndef SEPCS_SECRET_WIFI_SSID
#define SEPCS_SECRET_WIFI_SSID ""
#endif
#ifndef SEPCS_SECRET_WIFI_PASS
#define SEPCS_SECRET_WIFI_PASS ""
#endif
#ifndef SEPCS_SECRET_WIFI_ALT_SSID
#define SEPCS_SECRET_WIFI_ALT_SSID ""
#endif
#ifndef SEPCS_SECRET_WIFI_ALT_PASS
#define SEPCS_SECRET_WIFI_ALT_PASS ""
#endif
#ifndef SEPCS_SECRET_WIFI_THIRD_SSID
#define SEPCS_SECRET_WIFI_THIRD_SSID ""
#endif
#ifndef SEPCS_SECRET_WIFI_THIRD_PASS
#define SEPCS_SECRET_WIFI_THIRD_PASS ""
#endif
#ifndef SEPCS_SECRET_WIFI_FOURTH_SSID
#define SEPCS_SECRET_WIFI_FOURTH_SSID ""
#endif
#ifndef SEPCS_SECRET_WIFI_FOURTH_PASS
#define SEPCS_SECRET_WIFI_FOURTH_PASS ""
#endif
#ifndef SEPCS_SECRET_WIFI_HOTSPOT_SSID
#define SEPCS_SECRET_WIFI_HOTSPOT_SSID ""   // Mobile Hotspot cua may tinh (tram cau hinh)
#endif
#ifndef SEPCS_SECRET_WIFI_HOTSPOT_PASS
#define SEPCS_SECRET_WIFI_HOTSPOT_PASS ""
#endif

const char* WIFI_SSID         = SEPCS_SECRET_WIFI_SSID;          // 0: Wi-Fi nha
const char* WIFI_PASS         = SEPCS_SECRET_WIFI_PASS;
const char* WIFI_ALT_SSID     = SEPCS_SECRET_WIFI_ALT_SSID;      // 1: iotnhom5
const char* WIFI_ALT_PASS     = SEPCS_SECRET_WIFI_ALT_PASS;
const char* WIFI_THIRD_SSID   = SEPCS_SECRET_WIFI_THIRD_SSID;    // 2: UET-Wifi-T3
const char* WIFI_THIRD_PASS   = SEPCS_SECRET_WIFI_THIRD_PASS;
const char* WIFI_FOURTH_SSID  = SEPCS_SECRET_WIFI_FOURTH_SSID;   // 3: UET-Wifi-T4
const char* WIFI_FOURTH_PASS  = SEPCS_SECRET_WIFI_FOURTH_PASS;
const char* WIFI_HOTSPOT_SSID = SEPCS_SECRET_WIFI_HOTSPOT_SSID;  // 4: hotspot may tinh
const char* WIFI_HOTSPOT_PASS = SEPCS_SECRET_WIFI_HOTSPOT_PASS;

bool getWifiProfile(uint8_t slot, const char*& outSsid, const char*& outPass) {
    if (slot == 0)      { outSsid = WIFI_SSID;         outPass = WIFI_PASS;         }
    else if (slot == 1) { outSsid = WIFI_ALT_SSID;     outPass = WIFI_ALT_PASS;     }
    else if (slot == 2) { outSsid = WIFI_THIRD_SSID;   outPass = WIFI_THIRD_PASS;   }
    else if (slot == 3) { outSsid = WIFI_FOURTH_SSID;  outPass = WIFI_FOURTH_PASS;  }
    else if (slot == 4) { outSsid = WIFI_HOTSPOT_SSID; outPass = WIFI_HOTSPOT_PASS; }
    else                { outSsid = "";                outPass = ""; return false; }
    return (outSsid != nullptr && strlen(outSsid) > 0 && strcmp(outSsid, "TEN_WIFI_CUA_BAN") != 0);
}

int32_t wifiRank(uint8_t slot, int32_t rssi) {
    return (slot == WIFI_HOTSPOT_SLOT) ? rssi + 200 : rssi;
}
