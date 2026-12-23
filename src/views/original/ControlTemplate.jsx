import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function ControlTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{
        id: "page-control",
        className: "page-view",
        "data-page": "control",
      }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <h1 {...{}}>{"Điều khiển"}</h1>
          <Bound
            as="span"
            bindings={bindings}
            {...{ id: "ctl-mode-pill", className: "status-pill is-ok" }}
          >
            {"Mô phỏng"}
          </Bound>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "ctl-lock-banner",
            className: "stale-banner is-err",
            role: "status",
            hidden: true,
          }}
        >
          {
            "\n          Hệ thống đang khóa an toàn — hoàn tất 2 bước mở khóa trước khi bật điện.\n        "
          }
        </Bound>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "ctl-priority-bar",
            className: "priority-bar is-p5",
            role: "status",
            "aria-live": "polite",
          }}
        >
          <div {...{ className: "priority-main" }}>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "ctl-prio-badge", className: "prio-badge is-p5 mono" }}
            >
              {"P5"}
            </Bound>
            <Bound
              as="strong"
              bindings={bindings}
              {...{ id: "ctl-prio-title" }}
            >
              {"Bình thường / Standby"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "ctl-prio-reason", className: "priority-reason" }}
            >
              {"Vận hành bình thường · Sạc 100%, Quạt Tắt (0%)"}
            </Bound>
          </div>
          <span {...{ className: "priority-chain mono" }}>
            {
              "P0 PCCC > P1 Khóa/Lỗi > P2 Duyệt sạc > P3 Nhiệt/Khí > P4 Thủ công > P5 Mặc định"
            }
          </span>
        </Bound>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "ctl-pin-bar",
            className: "pin-lock-bar",
            role: "region",
            "aria-label": "Khóa PIN điều khiển nhóm",
            hidden: true,
          }}
        >
          <Bound
            as="span"
            bindings={bindings}
            {...{ id: "ctl-pin-msg", className: "mono" }}
          >
            {"Chế độ xem công khai · Nhập mã PIN nhóm để mở khóa điều khiển"}
          </Bound>
          <div {...{ className: "pin-lock-actions" }}>
            <Bound
              as="input"
              bindings={bindings}
              {...{
                id: "ctl-pin-input",
                className: "input mono",
                type: "password",
                autoComplete: "off",
                placeholder: "Mã PIN nhóm",
              }}
            />
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-ctl-pin-unlock",
                className: "btn btn-nv btn-sm",
              }}
            >
              {"Mở khóa"}
            </Bound>
          </div>
        </Bound>
        <div {...{ className: "ctrl-section" }}>
          <div {...{ className: "ctrl-section-head" }}>
            <Bound as="h2" bindings={bindings} {...{ id: "ctl-global-title" }}>
              {"Điều khiển tổng"}
            </Bound>
            <span {...{ className: "ctrl-section-sub" }}>
              {"Toàn bãi & khóa an toàn"}
            </span>
          </div>
          <div {...{ className: "control-grid" }}>
            <div {...{ className: "nv-panel ctrl-card" }}>
              <div {...{ className: "ctrl-head" }}>
                <Bound
                  as="h3"
                  bindings={bindings}
                  {...{ id: "ctl-gate-title" }}
                >
                  {"Barie cổng · D13"}
                </Bound>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{ id: "ctl-gate-val", className: "ctrl-state mono" }}
                >
                  {"Đang đóng"}
                </Bound>
              </div>
              <div {...{ className: "ctrl-actions" }}>
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-gate-open",
                    className: "btn btn-nv btn-sm",
                  }}
                >
                  {"Mở barie"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-gate-close",
                    className: "btn btn-outline btn-sm",
                  }}
                >
                  {"Đóng barie"}
                </Bound>
              </div>
            </div>
            <div {...{ className: "nv-panel ctrl-card" }}>
              <div {...{ className: "ctrl-head" }}>
                <Bound
                  as="h3"
                  bindings={bindings}
                  {...{ id: "ctl-relay-title" }}
                >
                  {"Nguồn sạc tổng · D22"}
                </Bound>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{
                    id: "ctl-relay-val",
                    className: "ctrl-state mono is-nv",
                  }}
                >
                  {"Đang bật"}
                </Bound>
              </div>
              <Bound
                as="div"
                bindings={bindings}
                {...{ id: "ctl-relay-actions", className: "ctrl-actions" }}
              >
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-relay-reset",
                    className: "btn btn-outline btn-sm",
                  }}
                >
                  {"1. Xác nhận"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-relay-arm",
                    className: "btn btn-nv btn-sm",
                  }}
                >
                  {"2. Bật điện"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-relay-trip",
                    className: "btn btn-danger btn-sm",
                  }}
                >
                  {"Dừng khẩn cấp"}
                </Bound>
              </Bound>
            </div>
            <div {...{ className: "nv-panel ctrl-card" }}>
              <div {...{ className: "ctrl-head" }}>
                <Bound as="h3" bindings={bindings} {...{ id: "ctl-fan-title" }}>
                  {"Quạt hút · D4"}
                </Bound>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{ id: "ctl-fan-val", className: "ctrl-state mono is-nv" }}
                >
                  {"Tắt (0%) · Mặc định"}
                </Bound>
              </div>
              <div
                {...{
                  className: "ctrl-actions",
                  role: "group",
                  "aria-label": "Chọn mức quạt hút: Tắt, Cảnh báo hoặc Mạnh",
                }}
              >
                <Bound
                  as="button"
                  bindings={bindings}
                  id="fan-auto"
                  {...{
                    type: "button",
                    className: "btn btn-outline btn-sm",
                    "data-fan-level": "-1",
                    "aria-pressed": "false",
                  }}
                >
                  {"Tự động"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  id="fan-0"
                  {...{
                    type: "button",
                    className: "btn btn-nv btn-sm",
                    "data-fan-level": "0",
                    "aria-pressed": "true",
                  }}
                >
                  {"Tắt (0%)"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  id="fan-80"
                  {...{
                    type: "button",
                    className: "btn btn-outline btn-sm",
                    "data-fan-level": "80",
                    "aria-pressed": "false",
                  }}
                >
                  {"Yếu (80%)"}
                </Bound>
                <Bound
                  as="button"
                  bindings={bindings}
                  id="fan-100"
                  {...{
                    type: "button",
                    className: "btn btn-outline btn-sm",
                    "data-fan-level": "100",
                    "aria-pressed": "false",
                  }}
                >
                  {"Mạnh (100%)"}
                </Bound>
              </div>
            </div>
            <div {...{ className: "nv-panel ctrl-card" }}>
              <div {...{ className: "ctrl-head" }}>
                <Bound
                  as="h3"
                  bindings={bindings}
                  {...{ id: "ctl-buzzer-title" }}
                >
                  {"Còi báo · D33"}
                </Bound>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{ id: "ctl-buzzer-val", className: "ctrl-state mono" }}
                >
                  {"Tắt"}
                </Bound>
              </div>
              <div {...{ className: "ctrl-actions" }}>
                <Bound
                  as="button"
                  bindings={bindings}
                  {...{
                    type: "button",
                    id: "btn-buzzer-toggle",
                    className: "btn btn-outline btn-sm",
                  }}
                >
                  {"Bật còi"}
                </Bound>
              </div>
            </div>
          </div>
        </div>
        <div {...{ className: "ctrl-section" }}>
          <div {...{ className: "ctrl-section-head" }}>
            <Bound as="h2" bindings={bindings} {...{ id: "ctl-pillars-title" }}>
              {"Điều khiển từng trụ"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{
                id: "ctl-pillars-summary",
                className: "ctrl-section-sub mono",
              }}
            >
              {"1/4 trụ cắm súng"}
            </Bound>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{
              id: "ctl-pillars-grid",
              className: "pillars-grid",
              "aria-label": "Điều khiển từng trụ sạc A01 đến A04",
            }}
          ></Bound>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{ id: "ctl-note", className: "fusion-note mono" }}
        >
          {
            "\n          Lệnh điều khiển áp dụng cho mô hình thử nghiệm 5V · ESP32 thật hoạt động chế độ chỉ đọc khi nối USB/LAN.\n        "
          }
        </Bound>
      </div>
    </Bound>
  );
}
