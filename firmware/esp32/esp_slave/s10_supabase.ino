// 10. SUPABASE REST API (LUU LICH SU 24/7)
#if ENABLE_SUPABASE_PUSH
bool hasValidSupabaseConfig() {
    return (WiFi.status() == WL_CONNECTED &&
            strlen(SUPABASE_URL) >= 12 &&
            strlen(SUPABASE_API_KEY) >= 20 &&
            strncmp(SUPABASE_API_KEY, "YOUR_", 5) != 0);
}

void supabasePost(const char* table, const String& jsonBody) {
    if (!hasValidSupabaseConfig()) return;
    if (ESP.getFreeHeap() < 42000) {
        Serial.println("[SUPABASE] Bo qua dot ghi vi RAM dang thap.");
        return;
    }

    WiFiClientSecure sbNet;
    sbNet.setInsecure();
    HTTPClient http;
    String endpoint = String(SUPABASE_URL) + "/rest/v1/" + table;
    if (!http.begin(sbNet, endpoint)) return;

    http.setTimeout(3500);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("apikey", SUPABASE_API_KEY);
    if (strncmp(SUPABASE_API_KEY, "eyJ", 3) == 0) {
        http.addHeader("Authorization", String("Bearer ") + SUPABASE_API_KEY);
    }
    http.addHeader("Prefer", "return=minimal");

    int code = http.POST(jsonBody);
    if (code >= 200 && code < 300) {
        Serial.printf("[SUPABASE] Ghi %s OK (HTTP %d)\n", table, code);
    } else {
        Serial.printf("[SUPABASE] Loi ghi %s (HTTP %d)\n", table, code);
    }
    http.end();
}

void pushTelemetryToSupabase() {
    String rows;
    rows.reserve(900);
    rows += "[";
    for (int i = 0; i < 4; i++) {
        if (i > 0) rows += ",";
        const char* st = !isOccupied[i] ? "EMPTY" : (chargingPower[i] > 0 ? "CHARGING" : "PARKED");
        const char* cb = (isOccupied[i] && chargingPower[i] > 0) ? "CONNECTED" : "NONE";
        rows += "{\"lot_id\":\"lot1\",\"board\":\"ESP32\",";
        rows += "\"slot_id\":\"" + String(SLOT_IDS[i]) + "\",";
        rows += "\"occupancy\":\"" + String(st) + "\",";
        rows += "\"cable_state\":\"" + String(cb) + "\",";
        rows += "\"temp_c\":" + (tempProbeActive[i] ? String(temperatures[i], 1) : String("null")) + ",";
        rows += "\"gas_pct\":" + String(gasPct) + ",";
        rows += "\"dist_cm\":" + String(distances[i], 1) + ",";
        rows += "\"fan_pct\":" + String(effectiveFanPct) + ",";
        rows += "\"fsm_state\":\"" + currentFsmState + "\",";
        rows += "\"source\":\"ESP32_BOARD\"}";
    }
    rows += "]";
    supabasePost("telemetry_logs", rows);
}

void pushSafetyEventToSupabase(const String& fromState, const String& toState, const String& note) {
    const char* sev = (toState == "TRIPPED") ? "CRITICAL" : (toState == "WARNING" ? "WARN" : "INFO");
    String body = "[{\"lot_id\":\"lot1\",\"slot_id\":\"ALL\",\"severity\":\"" + String(sev) + "\",";
    body += "\"event_type\":\"" + toState + "\",";
    body += "\"temp_c\":" + (anyTempProbeActive ? String(maxTempC, 1) : String("null")) + ",";
    body += "\"gas_pct\":" + String(gasPct) + ",";
    body += "\"message\":\"[ESP32-BOARD] " + jsonEscape(fromState + " -> " + toState + " (" + note + ")") + "\"}]";
    supabasePost("safety_events", body);
}
#endif

