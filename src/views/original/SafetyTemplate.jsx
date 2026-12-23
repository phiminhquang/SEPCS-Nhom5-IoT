import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function SafetyTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{ id: "page-safety", className: "page-view", "data-page": "safety" }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <h1 {...{}}>{"An toàn"}</h1>
          <div {...{ className: "page-head-actions" }}>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-saf-export-csv",
                className: "btn btn-outline btn-sm",
              }}
            >
              {"Xuất CSV"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "saf-state-badge", className: "status-pill is-ok" }}
            >
              {"An toàn"}
            </Bound>
          </div>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "fsm-strip",
            className: "fsm-strip",
            "aria-label": "6 trạng thái bảo vệ",
          }}
        >
          <div
            {...{ className: "fsm-step fsm-neutral", "data-fsm": "STARTUP" }}
          >
            <span {...{ className: "fsm-vi" }}>{"Khởi động"}</span>
            <span {...{ className: "fsm-code" }}>{"STARTUP"}</span>
          </div>
          <div
            {...{ className: "fsm-step fsm-neutral", "data-fsm": "STOPPED" }}
          >
            <span {...{ className: "fsm-vi" }}>{"Đang chờ"}</span>
            <span {...{ className: "fsm-code" }}>{"STOPPED"}</span>
          </div>
          <div
            {...{
              className: "fsm-step fsm-normal is-active",
              "data-fsm": "NORMAL",
            }}
          >
            <span {...{ className: "fsm-vi" }}>{"An toàn"}</span>
            <span {...{ className: "fsm-code" }}>{"NORMAL"}</span>
          </div>
          <div {...{ className: "fsm-step fsm-warn", "data-fsm": "WARNING" }}>
            <span {...{ className: "fsm-vi" }}>{"Cảnh báo"}</span>
            <span {...{ className: "fsm-code" }}>{"WARNING"}</span>
          </div>
          <div {...{ className: "fsm-step fsm-err", "data-fsm": "TRIPPED" }}>
            <span {...{ className: "fsm-vi" }}>{"Đã ngắt"}</span>
            <span {...{ className: "fsm-code" }}>{"TRIPPED"}</span>
          </div>
          <div {...{ className: "fsm-step fsm-err", "data-fsm": "FAULT" }}>
            <span {...{ className: "fsm-vi" }}>{"Lỗi cảm biến"}</span>
            <span {...{ className: "fsm-code" }}>{"FAULT"}</span>
          </div>
        </Bound>
        <div {...{ className: "nv-panel priority-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Thứ tự ưu tiên xử lý (P0 → P5)"}</h2>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "saf-prio-reason", className: "panel-meta mono" }}
            >
              {"P5 · Vận hành bình thường"}
            </Bound>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{
              id: "prio-strip",
              className: "prio-strip",
              "aria-label": "6 tầng ưu tiên P0 đến P5",
            }}
          >
            <div {...{ className: "prio-step is-p0", "data-prio": "P0" }}>
              <span {...{ className: "prio-code mono" }}>{"P0"}</span>
              <span {...{ className: "prio-name" }}>{"PCCC Khẩn"}</span>
            </div>
            <div {...{ className: "prio-step is-p1", "data-prio": "P1" }}>
              <span {...{ className: "prio-code mono" }}>{"P1"}</span>
              <span {...{ className: "prio-name" }}>{"Khóa / Lỗi CB"}</span>
            </div>
            <div {...{ className: "prio-step is-p2", "data-prio": "P2" }}>
              <span {...{ className: "prio-code mono" }}>{"P2"}</span>
              <span {...{ className: "prio-name" }}>{"Cổng duyệt sạc"}</span>
            </div>
            <div {...{ className: "prio-step is-p3", "data-prio": "P3" }}>
              <span {...{ className: "prio-code mono" }}>{"P3"}</span>
              <span {...{ className: "prio-name" }}>{"Giảm tốc T°/Khí"}</span>
            </div>
            <div {...{ className: "prio-step is-p4", "data-prio": "P4" }}>
              <span {...{ className: "prio-code mono" }}>{"P4"}</span>
              <span {...{ className: "prio-name" }}>{"Lệnh thủ công"}</span>
            </div>
            <div
              {...{ className: "prio-step is-p5 is-active", "data-prio": "P5" }}
            >
              <span {...{ className: "prio-code mono" }}>{"P5"}</span>
              <span {...{ className: "prio-name" }}>{"Bình thường"}</span>
            </div>
          </Bound>
        </div>
        <div {...{ className: "nv-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Ngưỡng cài đặt & Phản ứng"}</h2>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "saf-recovery-hint", className: "panel-meta mono" }}
            >
              {"Hệ thống an toàn"}
            </Bound>
          </div>
          <div {...{ className: "table-wrap" }}>
            <table {...{ className: "threshold-table" }}>
              <thead {...{}}>
                <tr {...{}}>
                  <th {...{ scope: "col" }}>{"Trạng thái"}</th>
                  <th {...{ scope: "col" }}>{"Ngưỡng"}</th>
                  <th {...{ scope: "col" }}>{"Hành động tự động"}</th>
                </tr>
              </thead>
              <tbody {...{}}>
                <tr {...{ "data-rule": "NORMAL", className: "is-active-rule" }}>
                  <td {...{}}>{"An toàn"}</td>
                  <td {...{ className: "mono" }}>{"< 40 °C · Khí < 40%"}</td>
                  <td {...{}}>
                    {
                      "Relay D22 đóng · 4 kênh LED sạc PWM độc lập · Quạt D4 mặc định Tắt (0%) · Trống 0/4 xe tự ngắt Relay D22"
                    }
                  </td>
                </tr>
                <tr {...{ "data-rule": "WARNING" }}>
                  <td {...{}}>{"Cảnh báo"}</td>
                  <td {...{ className: "mono" }}>{"≥ 40 °C · Khí ≥ 40%"}</td>
                  <td {...{}}>
                    {
                      "Cảnh báo P3 · quạt D4 80%, giảm PWM sạc ô nóng còn 50% · Từ 50 °C hoặc khí ≥ 50%: quạt 100%"
                    }
                  </td>
                </tr>
                <tr {...{ "data-rule": "HOT" }}>
                  <td {...{}}>{"Quá nhiệt / RoR"}</td>
                  <td {...{ className: "mono" }}>
                    {"≥ 60 °C · RoR ≥ 0,5 °C/s"}
                  </td>
                  <td {...{}}>
                    {
                      "Ngắt Relay D22 & 4 nhánh sạc · Mở Barie thoát hiểm (680 µs) · Quạt D4 100% & còi D33"
                    }
                  </td>
                </tr>
                <tr {...{ "data-rule": "GAS" }}>
                  <td {...{}}>{"Rò khí / cháy"}</td>
                  <td {...{ className: "mono" }}>{"≥ 60% (≥ 2220 ADC) giữ 1,5 s"}</td>
                  <td {...{}}>
                    {
                      "Ngắt Relay D22 & 4 nhánh sạc · Mở Barie thoát hiểm (680 µs) · Quạt D4 100% & còi D33"
                    }
                  </td>
                </tr>
                <tr {...{ "data-rule": "FAULT" }}>
                  <td {...{}}>{"Lỗi cảm biến"}</td>
                  <td {...{ className: "mono" }}>
                    {"1–3 ô: khóa ô · 4/4 ô: nghiêm trọng"}
                  </td>
                  <td {...{}}>
                    {
                      "Khóa riêng ô lỗi; 4/4 ô lỗi → ngắt Relay D22, còi D33 & sửa chữa"
                    }
                  </td>
                </tr>
                <tr {...{ "data-rule": "RECOVERY" }}>
                  <td {...{}}>{"Khôi phục"}</td>
                  <td {...{ className: "mono" }}>
                    {"< 40 °C & < 40% · an toàn"}
                  </td>
                  <td {...{}}>
                    {"Cảm biến ổn định → Xác nhận (Reset) → Bật điện (Arm)"}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{ id: "saf-recovery-actions", className: "recovery-steps" }}
          >
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "saf-btn-reset",
                className: "btn btn-outline",
              }}
            >
              {"1. Xác nhận an toàn"}
            </Bound>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "saf-btn-arm",
                className: "btn btn-nv",
              }}
            >
              {"2. Bật cấp điện"}
            </Bound>
          </Bound>
        </div>
        <div {...{ className: "safety-two-col" }}>
          <div {...{ className: "nv-panel" }}>
            <div {...{ className: "panel-bar" }}>
              <h2 {...{}}>{"Xe đang sạc"}</h2>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "saf-charging-count", className: "mono text-nv" }}
              >
                {"1 xe"}
              </Bound>
            </div>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "saf-charging-list", className: "charging-list" }}
            ></Bound>
          </div>
          <div {...{ className: "nv-panel" }}>
            <div {...{ className: "panel-bar" }}>
              <h2 {...{}}>{"Theo dõi khí & nhiệt"}</h2>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "saf-gas-val", className: "mono" }}
              >
                {"Khí 12% · 29.4 °C"}
              </Bound>
            </div>
            <div {...{ className: "meter-stack" }}>
              <div {...{ className: "meter-block" }}>
                <div {...{ className: "meter-head" }}>
                  <span {...{ className: "meter-label" }}>{"Khí MQ-2"}</span>
                  <Bound
                    as="strong"
                    bindings={bindings}
                    {...{
                      id: "saf-gas-reading",
                      className: "meter-reading mono",
                    }}
                  >
                    {"12 %"}
                  </Bound>
                </div>
                <div
                  {...{
                    className: "gas-meter",
                    "aria-label": "Mức khí MQ-2 hiện tại",
                  }}
                >
                  <Bound
                    as="div"
                    bindings={bindings}
                    {...{ id: "saf-gas-bar", className: "gas-meter-fill" }}
                  ></Bound>
                  <span {...{ className: "gas-mark m-reset" }}>{"40%"}</span>
                  <span {...{ className: "gas-mark m-trip" }}>{"60%"}</span>
                </div>
              </div>
              <div {...{ className: "meter-block" }}>
                <div {...{ className: "meter-head" }}>
                  <span {...{ className: "meter-label" }}>{"Nhiệt độ"}</span>
                  <Bound
                    as="strong"
                    bindings={bindings}
                    {...{
                      id: "saf-temp-reading",
                      className: "meter-reading mono",
                    }}
                  >
                    {"29.4 °C"}
                  </Bound>
                </div>
                <div
                  {...{
                    className: "gas-meter",
                    "aria-label": "Mức nhiệt độ hiện tại",
                  }}
                >
                  <Bound
                    as="div"
                    bindings={bindings}
                    {...{ id: "saf-temp-bar", className: "gas-meter-fill" }}
                  ></Bound>
                  <span {...{ className: "gas-mark m-temp-warn" }}>
                    {"40°C"}
                  </span>
                  <span {...{ className: "gas-mark m-temp-trip" }}>
                    {"60°C"}
                  </span>
                </div>
              </div>
            </div>
            <Bound
              as="canvas"
              bindings={bindings}
              {...{
                id: "saf-sparkline",
                className: "sparkline-canvas",
                width: "520",
                height: "108",
                role: "img",
                "aria-label": "Biểu đồ nhiệt độ và khí",
              }}
            ></Bound>
          </div>
        </div>
        <div {...{ className: "nv-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Cơ cấu chấp hành"}</h2>
          </div>
          <div {...{ className: "actuator-strip" }}>
            <div {...{ className: "act-tile" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "act-relay-name", className: "act-name" }}
              >
                {"Relay D22"}
              </Bound>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "act-relay", className: "act-val mono is-ok" }}
              >
                {"Đang bật"}
              </Bound>
            </div>
            <div {...{ className: "act-tile" }}>
              <span {...{ className: "act-name" }}>{"Tải 5V"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "act-load", className: "act-val mono is-ok" }}
              >
                {"Đang cấp"}
              </Bound>
            </div>
            <div {...{ className: "act-tile" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "act-fan-name", className: "act-name" }}
              >
                {"Quạt D4"}
              </Bound>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "act-fan", className: "act-val mono is-ok" }}
              >
                {"0%"}
              </Bound>
            </div>
            <div {...{ className: "act-tile" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "act-buzzer-name", className: "act-name" }}
              >
                {"Còi D33"}
              </Bound>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "act-buzzer", className: "act-val mono is-muted" }}
              >
                {"Tắt"}
              </Bound>
            </div>
            <div {...{ className: "act-tile" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "act-gate-name", className: "act-name" }}
              >
                {"Barie D13"}
              </Bound>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "act-gate", className: "act-val mono is-muted" }}
              >
                {"Đóng"}
              </Bound>
            </div>
          </div>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{ id: "saf-cloud-panel", className: "nv-panel" }}
        >
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Lịch sử Cloud (Supabase)"}</h2>
            <div {...{ className: "page-head-actions" }}>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "saf-cloud-meta", className: "panel-meta mono" }}
              >
                {"Chưa cấu hình Supabase"}
              </Bound>
              <Bound
                as="button"
                bindings={bindings}
                {...{
                  type: "button",
                  id: "btn-saf-sync-sb",
                  className: "btn btn-outline btn-sm",
                }}
              >
                {"Làm mới DB"}
              </Bound>
            </div>
          </div>
          <div {...{ className: "table-wrap" }}>
            <table {...{ className: "threshold-table cloud-log-table" }}>
              <thead {...{}}>
                <tr {...{}}>
                  <th {...{ scope: "col" }}>{"Thời gian"}</th>
                  <th {...{ scope: "col" }}>{"Ô / Mạch"}</th>
                  <th {...{ scope: "col" }}>{"Trạng thái"}</th>
                  <th {...{ scope: "col" }}>{"Nhiệt · Khí · Siêu âm"}</th>
                  <th {...{ scope: "col" }}>{"Quạt · Nguồn"}</th>
                </tr>
              </thead>
              <Bound
                as="tbody"
                bindings={bindings}
                {...{ id: "saf-cloud-tbody" }}
              >
                <tr {...{}}>
                  <td {...{ colspan: "5", className: "text-muted" }}>
                    {
                      "Kết nối Supabase trong mục Cảm biến → Mạch ESP để xem & lưu lịch sử 24/7."
                    }
                  </td>
                </tr>
              </Bound>
            </table>
          </div>
        </Bound>
      </div>
    </Bound>
  );
}
