import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function SensorsTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{
        id: "page-sensors",
        className: "page-view",
        "data-page": "sensors",
      }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <h1 {...{}}>{"Cảm biến"}</h1>
          <Bound
            as="span"
            bindings={bindings}
            {...{ id: "sen-health-pill", className: "status-pill is-ok" }}
          >
            {"10/11 hoạt động"}
          </Bound>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "sensor-grid",
            className: "sensor-grid",
            role: "listbox",
            "aria-label": "Danh sách cảm biến",
          }}
        ></Bound>
        <Bound
          as="div"
          bindings={bindings}
          {...{ id: "sensor-detail-panel", className: "nv-panel" }}
        >
          <div {...{ className: "panel-bar" }}>
            <Bound as="h2" bindings={bindings} {...{ id: "sen-detail-title" }}>
              {"Camera AI · Camera_Vision"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "sen-detail-status", className: "status-pill is-ok" }}
            >
              {"Hoạt động"}
            </Bound>
          </div>
          <Bound as="div" bindings={bindings} {...{ id: "sen-camera-panel" }}>
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "sen-cam-unit",
                className: "sensor-units-grid is-single",
              }}
            ></Bound>
            <div {...{ className: "cam-connect-grid" }}>
              <div {...{ className: "cam-field" }}>
                <label {...{ htmlFor: "cam-lan-ip", className: "field-label" }}>
                  {"IP LAN máy chủ Web"}
                </label>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="input"
                    bindings={bindings}
                    {...{
                      id: "cam-lan-ip",
                      className: "input mono",
                      type: "text",
                      autoComplete: "off",
                      spellCheck: "false",
                      defaultValue: "10.11.189.120:18891",
                    }}
                  />
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-copy-ip",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Sao chép"}
                  </Bound>
                </div>
              </div>
              <div {...{ className: "cam-field" }}>
                <label
                  {...{ htmlFor: "cam-endpoint", className: "field-label" }}
                >
                  {"Đường dẫn API"}
                </label>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="input"
                    bindings={bindings}
                    {...{
                      id: "cam-endpoint",
                      className: "input mono",
                      type: "text",
                      readOnly: true,
                      defaultValue: "/api/camera-slots",
                    }}
                  />
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-copy-endpoint",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Sao chép"}
                  </Bound>
                </div>
              </div>
              <div {...{ className: "cam-field" }}>
                <label {...{ htmlFor: "cam-token", className: "field-label" }}>
                  {"Token LAN (EV_DEVICE_TOKEN)"}
                </label>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="input"
                    bindings={bindings}
                    {...{
                      id: "cam-token",
                      className: "input mono",
                      type: "password",
                      autoComplete: "off",
                      spellCheck: "false",
                    }}
                  />
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-toggle-token",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Hiện"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-copy-token",
                      className: "btn btn-nv btn-sm",
                    }}
                  >
                    {"Sao chép"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-gen-token",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Tạo mới"}
                  </Bound>
                </div>
              </div>
            </div>
            <div {...{ className: "cam-sync-bar" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "cam-sync-status", className: "mono" }}
              >
                {"Đồng bộ Camera_Vision: Sẵn sàng"}
              </Bound>
              <Bound
                as="div"
                bindings={bindings}
                {...{ id: "cam-slots-summary", className: "cam-slots-chips" }}
              ></Bound>
            </div>
          </Bound>
          <Bound
            as="div"
            bindings={bindings}
            {...{ id: "sen-esp-panel", hidden: true }}
          >
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "sen-esp-unit",
                className: "sensor-units-grid is-single",
              }}
            ></Bound>
            <div {...{ className: "esp-config-row" }}>
              <div {...{ className: "cam-field" }}>
                <span {...{ className: "field-label" }}>
                  {"Loại vi điều khiển (tùy chỉnh)"}
                </span>
                <div
                  {...{
                    className: "seg-group",
                    role: "group",
                    "aria-label": "Chọn loại bo mạch ESP",
                  }}
                >
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn is-active",
                      "data-hw-board": "esp32",
                      "aria-pressed": "true",
                    }}
                  >
                    {"ESP32"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn",
                      "data-hw-board": "esp8266",
                      "aria-pressed": "false",
                    }}
                  >
                    {"ESP8266"}
                  </button>
                </div>
              </div>
              <div {...{ className: "cam-field" }}>
                <span {...{ className: "field-label" }}>
                  {"Chế độ kết nối"}
                </span>
                <div
                  {...{
                    className: "seg-group",
                    role: "group",
                    "aria-label": "Chọn chế độ kết nối ESP",
                  }}
                >
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn is-active",
                      "data-hw-mode": "auto",
                      "aria-pressed": "true",
                    }}
                  >
                    {"Tự động"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn",
                      "data-hw-mode": "server",
                      "aria-pressed": "false",
                    }}
                  >
                    {"Máy chủ LAN"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn",
                      "data-hw-mode": "direct",
                      "aria-pressed": "false",
                    }}
                  >
                    {"Trực tiếp ESP"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "seg-btn",
                      "data-hw-mode": "mqtt",
                      "aria-pressed": "false",
                    }}
                  >
                    {"EMQX Cloud"}
                  </button>
                </div>
              </div>
            </div>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "esp-lan-block", className: "cam-connect-grid" }}
            >
              <div {...{ className: "cam-field" }}>
                <Bound
                  as="label"
                  bindings={bindings}
                  {...{
                    htmlFor: "esp-host-input",
                    id: "esp-host-label",
                    className: "field-label",
                  }}
                >
                  {"Địa chỉ IP bo mạch ESP / Máy chủ LAN"}
                </Bound>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="input"
                    bindings={bindings}
                    {...{
                      id: "esp-host-input",
                      className: "input mono",
                      type: "text",
                      autoComplete: "off",
                      spellCheck: "false",
                      placeholder: "192.168.1.55",
                    }}
                  />
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-esp-test",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Kiểm tra"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-esp-apply",
                      className: "btn btn-nv btn-sm",
                    }}
                  >
                    {"Kết nối"}
                  </Bound>
                </div>
              </div>
              <div {...{ className: "cam-field" }}>
                <label
                  {...{
                    htmlFor: "esp-endpoint-preview",
                    className: "field-label",
                  }}
                >
                  {"API đồng bộ phần cứng (Telemetry & Điều khiển)"}
                </label>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="input"
                    bindings={bindings}
                    {...{
                      id: "esp-endpoint-preview",
                      className: "input mono",
                      type: "text",
                      readOnly: true,
                      defaultValue: "POST /api/telemetry · GET /api/state",
                    }}
                  />
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-copy-esp-ep",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Sao chép"}
                  </Bound>
                </div>
              </div>
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "esp-mqtt-block",
                className: "cloud-subpanel",
                hidden: true,
              }}
            >
              <div {...{ className: "cloud-subhead" }}>
                <span {...{ className: "field-label" }}>
                  {"Kết nối Realtime · EMQX Cloud (MQTT over WebSocket TLS)"}
                </span>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{
                    id: "mqtt-status-badge",
                    className: "status-pill is-muted",
                  }}
                >
                  {"Chưa kết nối"}
                </Bound>
              </div>
              <div {...{ className: "cam-connect-grid" }}>
                <div {...{ className: "cloud-two-col" }}>
                  <div {...{ className: "cam-field" }}>
                    <label
                      {...{ htmlFor: "mqtt-url", className: "field-label" }}
                    >
                      {"EMQX WebSocket URL (WSS :8084)"}
                    </label>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "mqtt-url",
                        className: "input mono",
                        type: "text",
                        autoComplete: "off",
                        spellCheck: "false",
                        placeholder:
                          "wss://m116b616.ala.asia-southeast1.emqxsl.com:8084/mqtt",
                      }}
                    />
                  </div>
                  <div {...{ className: "cam-field" }}>
                    <label
                      {...{ htmlFor: "mqtt-prefix", className: "field-label" }}
                    >
                      {"Topic Prefix"}
                    </label>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "mqtt-prefix",
                        className: "input mono",
                        type: "text",
                        autoComplete: "off",
                        spellCheck: "false",
                        defaultValue: "sepcs/v1/lot1",
                      }}
                    />
                  </div>
                </div>
                <div {...{ className: "cloud-two-col" }}>
                  <div {...{ className: "cam-field" }}>
                    <label
                      {...{ htmlFor: "mqtt-user", className: "field-label" }}
                    >
                      {"Username (sepcs_web)"}
                    </label>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "mqtt-user",
                        className: "input mono",
                        type: "text",
                        autoComplete: "off",
                        spellCheck: "false",
                        placeholder: "sepcs_web",
                      }}
                    />
                  </div>
                  <div {...{ className: "cam-field" }}>
                    <label
                      {...{ htmlFor: "mqtt-pass", className: "field-label" }}
                    >
                      {"Password"}
                    </label>
                    <div {...{ className: "input-row" }}>
                      <Bound
                        as="input"
                        bindings={bindings}
                        {...{
                          id: "mqtt-pass",
                          className: "input mono",
                          type: "password",
                          autoComplete: "off",
                          spellCheck: "false",
                          placeholder: "••••••••",
                        }}
                      />
                      <Bound
                        as="button"
                        bindings={bindings}
                        {...{
                          type: "button",
                          id: "btn-toggle-mqtt-pass",
                          className: "btn btn-outline btn-sm",
                        }}
                      >
                        {"Hiện"}
                      </Bound>
                    </div>
                  </div>
                </div>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-mqtt-connect",
                      className: "btn btn-nv btn-sm",
                    }}
                  >
                    {"Kết nối EMQX"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-mqtt-disconnect",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Ngắt kết nối"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-copy-mqtt-topic",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Sao chép Topic"}
                  </Bound>
                </div>
              </div>
            </Bound>
            <div {...{ className: "cam-sync-bar" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "esp-sync-status", className: "mono" }}
              >
                {
                  "Chế độ Tự động · Sẵn sàng kết nối ESP32 / ESP8266 (EMQX + Supabase)"
                }
              </Bound>
              <Bound
                as="div"
                bindings={bindings}
                {...{ id: "esp-pin-chips", className: "cam-slots-chips" }}
              ></Bound>
            </div>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "esp-supabase-box", className: "cloud-subpanel" }}
            >
              <div {...{ className: "cloud-subhead" }}>
                <span {...{ className: "field-label" }}>
                  {"Cơ sở dữ liệu 24/7 · Supabase PostgreSQL & Chia sẻ nhóm"}
                </span>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{
                    id: "sb-status-badge",
                    className: "status-pill is-muted",
                  }}
                >
                  {"Chưa cấu hình"}
                </Bound>
              </div>
              <div {...{ className: "cam-connect-grid" }}>
                <div {...{ className: "cloud-two-col" }}>
                  <div {...{ className: "cam-field" }}>
                    <label {...{ htmlFor: "sb-url", className: "field-label" }}>
                      {"Supabase Project URL"}
                    </label>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "sb-url",
                        className: "input mono",
                        type: "text",
                        autoComplete: "off",
                        spellCheck: "false",
                        placeholder: "https://sqadoiwublxjkuuubyku.supabase.co",
                      }}
                    />
                  </div>
                  <div {...{ className: "cam-field" }}>
                    <label
                      {...{ htmlFor: "cloud-pin", className: "field-label" }}
                    >
                      {"Mã PIN điều khiển nhóm (tùy chọn)"}
                    </label>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "cloud-pin",
                        className: "input mono",
                        type: "password",
                        autoComplete: "off",
                        spellCheck: "false",
                        placeholder: "Trống = mở · Nhập PIN để khóa người lạ",
                      }}
                    />
                  </div>
                </div>
                <div {...{ className: "cam-field" }}>
                  <label {...{ htmlFor: "sb-key", className: "field-label" }}>
                    {"Supabase Publishable / Anon Key"}
                  </label>
                  <div {...{ className: "input-row" }}>
                    <Bound
                      as="input"
                      bindings={bindings}
                      {...{
                        id: "sb-key",
                        className: "input mono",
                        type: "password",
                        autoComplete: "off",
                        spellCheck: "false",
                        placeholder: "sb_publishable_... hoặc eyJhbGci...",
                      }}
                    />
                    <Bound
                      as="button"
                      bindings={bindings}
                      {...{
                        type: "button",
                        id: "btn-toggle-sb-key",
                        className: "btn btn-outline btn-sm",
                      }}
                    >
                      {"Hiện"}
                    </Bound>
                  </div>
                </div>
                <div {...{ className: "input-row" }}>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-sb-sync",
                      className: "btn btn-nv btn-sm",
                    }}
                  >
                    {"Lưu & Đồng bộ DB"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-sb-push",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Ghi thử 1 mẫu"}
                  </Bound>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-share-link",
                      className: "btn btn-outline btn-sm",
                    }}
                  >
                    {"Tạo link chia sẻ nhóm"}
                  </Bound>
                </div>
              </div>
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "sen-esp-kv", className: "kv-list" }}
            ></Bound>
          </Bound>
          <Bound
            as="div"
            bindings={bindings}
            {...{ id: "sen-generic-panel", hidden: true }}
          >
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "sen-units-grid", className: "sensor-units-grid" }}
            ></Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "sen-detail-kv", className: "kv-list" }}
            ></Bound>
          </Bound>
        </Bound>
      </div>
    </Bound>
  );
}
