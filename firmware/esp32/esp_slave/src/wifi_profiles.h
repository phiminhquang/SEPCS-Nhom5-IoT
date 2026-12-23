// Module danh sach Wi-Fi cua SEPCS (dung chung ESP32 esp_slave.ino va ESP8266 esp_master.ino).
// Ten/mat khau lay tu ../Secrets.h (gitignore) luc bien dich. Them/doi mang: sua Secrets.h
// (hoac chay scripts/wifi_config_tool.py), roi bien dich + nap lai.
#pragma once
#include <Arduino.h>

constexpr uint8_t WIFI_PROFILE_COUNT = 5;   // 0 Nha | 1 iotnhom5 | 2 T3 | 3 T4 | 4 Hotspot may tinh
constexpr uint8_t WIFI_HOTSPOT_SLOT  = 4;   // Hotspot duoc uu tien khi quet thay

extern const char* WIFI_SSID;
extern const char* WIFI_PASS;
extern const char* WIFI_ALT_SSID;
extern const char* WIFI_ALT_PASS;
extern const char* WIFI_THIRD_SSID;
extern const char* WIFI_THIRD_PASS;
extern const char* WIFI_FOURTH_SSID;
extern const char* WIFI_FOURTH_PASS;
extern const char* WIFI_HOTSPOT_SSID;
extern const char* WIFI_HOTSPOT_PASS;

// Lay SSID/mat khau cua o 'slot'. Tra false neu o trong hoac chua cau hinh.
bool getWifiProfile(uint8_t slot, const char*& outSsid, const char*& outPass);

// Thu hang de chon mang: RSSI, rieng hotspot +200 de luon dung dau khi quet thay.
int32_t wifiRank(uint8_t slot, int32_t rssi);
