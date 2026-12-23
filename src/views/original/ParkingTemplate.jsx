import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function ParkingTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{
        id: "page-parking",
        className: "page-view",
        "data-page": "parking",
      }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <h1 {...{}}>{"Bãi đỗ"}</h1>
          <div {...{ className: "kpi-bar", "aria-label": "Chỉ số hiện tại" }}>
            <div {...{ className: "kpi-chip" }}>
              <span {...{ className: "kpi-label" }}>{"Trống"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "pk-free", className: "kpi-val is-muted" }}
              >
                {"--/4"}
              </Bound>
            </div>
            <div {...{ className: "kpi-chip" }}>
              <span {...{ className: "kpi-label" }}>{"Đang sạc"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "pk-chg", className: "kpi-val is-muted" }}
              >
                {"--"}
              </Bound>
            </div>
            <Bound
              as="div"
              bindings={bindings}
              {...{ className: "kpi-chip", id: "pk-fan-box" }}
            >
              <span {...{ className: "kpi-label" }}>{"Công suất quạt"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "pk-fan", className: "kpi-val is-muted" }}
              >
                {"--"}
              </Bound>
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{ className: "kpi-chip", id: "pk-gas-box" }}
            >
              <span {...{ className: "kpi-label" }}>{"Khí"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "pk-gas", className: "kpi-val is-muted" }}
              >
                {"--"}
              </Bound>
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{ className: "kpi-chip", id: "pk-status-box" }}
            >
              <span {...{ className: "kpi-label" }}>{"Trạng thái"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "pk-status", className: "kpi-val is-muted" }}
              >
                {"Chờ kết nối"}
              </Bound>
            </Bound>
          </div>
        </div>
        <div {...{ className: "nv-panel parking-lot-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Sơ đồ đỗ song song"}</h2>
            <div {...{ className: "bay-legend", "aria-label": "Trạng thái ô" }}>
              <span {...{}}>
                <i {...{ className: "sq sq-empty", "aria-hidden": "true" }}></i>
                {"Trống"}
              </span>
              <span {...{}}>
                <i
                  {...{ className: "sq sq-confirming", "aria-hidden": "true" }}
                ></i>
                {"Đang nhận xe"}
              </span>
              <span {...{}}>
                <i
                  {...{ className: "sq sq-parked", "aria-hidden": "true" }}
                ></i>
                {"Chờ cắm dây"}
              </span>
              <span {...{}}>
                <i
                  {...{ className: "sq sq-charging", "aria-hidden": "true" }}
                ></i>
                {"Đang sạc"}
              </span>
              <span {...{}}>
                <i
                  {...{ className: "sq sq-misaligned", "aria-hidden": "true" }}
                ></i>
                {"Đỗ lệch"}
              </span>
              <span {...{}}>
                <i {...{ className: "sq sq-fault", "aria-hidden": "true" }}></i>
                {"Khóa PCCC"}
              </span>
            </div>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{
              id: "mobile-bay-nums",
              className: "mobile-bay-nums",
              role: "tablist",
              "aria-label": "Chọn nhanh ô đỗ 1 đến 4",
            }}
          >
            <button
              {...{
                type: "button",
                className: "bay-num-btn is-active",
                "data-bay-idx": "0",
                role: "tab",
                "aria-selected": "true",
              }}
            >
              <span
                {...{ className: "bay-num-dot", "aria-hidden": "true" }}
              ></span>
              <span {...{}}>{"1"}</span>
            </button>
            <button
              {...{
                type: "button",
                className: "bay-num-btn",
                "data-bay-idx": "1",
                role: "tab",
                "aria-selected": "false",
              }}
            >
              <span
                {...{ className: "bay-num-dot", "aria-hidden": "true" }}
              ></span>
              <span {...{}}>{"2"}</span>
            </button>
            <button
              {...{
                type: "button",
                className: "bay-num-btn",
                "data-bay-idx": "2",
                role: "tab",
                "aria-selected": "false",
              }}
            >
              <span
                {...{ className: "bay-num-dot", "aria-hidden": "true" }}
              ></span>
              <span {...{}}>{"3"}</span>
            </button>
            <button
              {...{
                type: "button",
                className: "bay-num-btn",
                "data-bay-idx": "3",
                role: "tab",
                "aria-selected": "false",
              }}
            >
              <span
                {...{ className: "bay-num-dot", "aria-hidden": "true" }}
              ></span>
              <span {...{}}>{"4"}</span>
            </button>
          </Bound>
          <div {...{ className: "driveway-lane" }}>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "pk-gate-tag", className: "mono driveway-gate" }}
            >
              {"Barie: Đóng"}
            </Bound>
            <span {...{ className: "driveway-label" }}>{"Lối xe chạy →"}</span>
          </div>
          <div {...{ className: "bays-carousel-wrap" }}>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-bay-prev",
                className: "bay-nav-arrow is-prev",
                "aria-label": "Ô đỗ trước",
              }}
            >
              {"‹"}
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "bays-grid",
                className: "bays-parallel",
                role: "listbox",
                "aria-label": "4 ô đỗ song song A01 đến A04",
              }}
            ></Bound>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-bay-next",
                className: "bay-nav-arrow is-next",
                "aria-label": "Ô đỗ tiếp theo",
              }}
            >
              {"›"}
            </Bound>
          </div>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{ id: "bay-pick-prompt", className: "nv-panel bay-pick-prompt" }}
        >
          <div {...{ className: "bay-pick-title" }}>
            {"Chọn 1 ô sạc phía trên để mở biểu đồ theo dõi"}
          </div>
          <p {...{ className: "bay-pick-sub" }}>
            {
              "Sau khi chọn ô, biểu đồ nhiệt độ, công suất và nút điều khiển sạc sẽ mở ra. Khi chưa bắt đầu sạc, bạn có thể bấm 2 lần vào ô hiện tại để thoát hoặc đổi sang ô chưa có xe; sau khi đã bắt đầu sạc sẽ khóa tới khi xe rời ô."
            }
          </p>
        </Bound>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "bay-detail-panel",
            className: "nv-panel bay-detail-panel",
            hidden: true,
          }}
        >
          <div {...{ className: "panel-bar" }}>
            <div {...{ className: "sel-head-left" }}>
              <Bound as="h2" bindings={bindings} {...{ id: "sel-title" }}>
                {"Ô A01"}
              </Bound>
              <Bound
                as="button"
                bindings={bindings}
                {...{
                  type: "button",
                  id: "btn-release-bay",
                  className: "btn btn-outline btn-sm",
                  hidden: true,
                }}
              >
                {"Đổi ô khác"}
              </Bound>
              <Bound
                as="span"
                bindings={bindings}
                {...{
                  id: "bay-charge-lock-tag",
                  className: "bay-lock-tag mono",
                  hidden: true,
                }}
              >
                {"Đã khóa phiên sạc · Chờ xe rời ô"}
              </Bound>
            </div>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "sel-tag", className: "sel-tag mono" }}
            >
              {"76%"}
            </Bound>
          </div>
          <div {...{ className: "bay-telemetry-cards" }}>
            <div {...{ className: "tele-card" }}>
              <div {...{ className: "tele-head" }}>
                <div {...{ className: "tele-meta" }}>
                  <span {...{ className: "tele-label" }}>
                    {"Biểu đồ nhiệt độ"}
                  </span>
                  <Bound
                    as="strong"
                    bindings={bindings}
                    {...{ id: "sel-temp-val", className: "tele-big mono" }}
                  >
                    {"29.4 °C"}
                  </Bound>
                </div>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{ id: "sel-temp-sub", className: "tele-sub" }}
                >
                  {"Bình thường"}
                </Bound>
              </div>
              <Bound
                as="canvas"
                bindings={bindings}
                {...{
                  id: "pk-temp-chart",
                  className: "mini-sparkline",
                  width: "440",
                  height: "84",
                  role: "img",
                  "aria-label": "Biểu đồ nhiệt độ ô đang chọn",
                }}
              ></Bound>
            </div>
            <div {...{ className: "tele-card" }}>
              <div {...{ className: "tele-head" }}>
                <div {...{ className: "tele-meta" }}>
                  <span {...{ className: "tele-label" }}>
                    {"Biểu đồ công suất sạc"}
                  </span>
                  <Bound
                    as="strong"
                    bindings={bindings}
                    {...{
                      id: "sel-power-val",
                      className: "tele-big mono is-nv",
                    }}
                  >
                    {"2.5 W"}
                  </Bound>
                </div>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{ id: "sel-power-sub", className: "tele-sub" }}
                >
                  {"5V · 0.5A mô phỏng"}
                </Bound>
              </div>
              <Bound
                as="canvas"
                bindings={bindings}
                {...{
                  id: "pk-power-chart",
                  className: "mini-sparkline",
                  width: "440",
                  height: "84",
                  role: "img",
                  "aria-label": "Biểu đồ công suất sạc ô đang chọn",
                }}
              ></Bound>
            </div>
          </div>
          <div {...{ className: "detail-split" }}>
            <div {...{ className: "kv-list" }}>
              <div {...{ className: "kv-row" }}>
                <span {...{}}>{"Trạng thái"}</span>
                <Bound as="strong" bindings={bindings} {...{ id: "sel-state" }}>
                  {"Đang sạc · 76%"}
                </Bound>
              </div>
              <div {...{ className: "kv-row" }}>
                <span {...{}}>{"Loại ô"}</span>
                <Bound as="strong" bindings={bindings} {...{ id: "sel-hw" }}>
                  {"Cổng sạc 5V"}
                </Bound>
              </div>
              <div {...{ className: "kv-row" }}>
                <span {...{}}>{"Camera AI"}</span>
                <Bound as="strong" bindings={bindings} {...{ id: "sel-cam" }}>
                  {"Đúng vạch · Đã cắm"}
                </Bound>
              </div>
              <div {...{ className: "kv-row" }}>
                <span {...{}}>{"Nguồn sạc"}</span>
                <Bound
                  as="strong"
                  bindings={bindings}
                  {...{ id: "sel-relay", className: "mono text-nv" }}
                >
                  {"Đang cấp điện"}
                </Bound>
              </div>
            </div>
            <div {...{ className: "detail-controls" }}>
              <Bound
                as="div"
                bindings={bindings}
                {...{ id: "sel-soc-wrap", className: "soc-selector-wrap" }}
              >
                <span {...{ className: "field-label" }}>{"Mức pin sạc"}</span>
                <div
                  {...{
                    className: "soc-selector",
                    role: "group",
                    "aria-label": "Chọn mức pin sạc",
                  }}
                >
                  <button
                    {...{
                      type: "button",
                      className: "soc-btn",
                      "data-target-soc": "80",
                      "aria-pressed": "false",
                    }}
                  >
                    {"80%"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "soc-btn",
                      "data-target-soc": "90",
                      "aria-pressed": "false",
                    }}
                  >
                    {"90%"}
                  </button>
                  <button
                    {...{
                      type: "button",
                      className: "soc-btn is-active",
                      "data-target-soc": "100",
                      "aria-pressed": "true",
                    }}
                  >
                    {"100%"}
                  </button>
                </div>
              </Bound>
              <Bound
                as="div"
                bindings={bindings}
                {...{
                  id: "sel-meter-wrap",
                  className: "sel-meter-wrap",
                  hidden: true,
                }}
              >
                <div {...{ className: "sel-meter-head" }}>
                  <Bound
                    as="span"
                    bindings={bindings}
                    {...{ id: "sel-meter-label" }}
                  >
                    {"Tiến độ sạc"}
                  </Bound>
                  <Bound
                    as="strong"
                    bindings={bindings}
                    {...{ id: "sel-meter-pct", className: "mono text-nv" }}
                  >
                    {"76%"}
                  </Bound>
                </div>
                <div
                  {...{
                    className: "charge-bar is-charging",
                    "aria-hidden": "true",
                  }}
                >
                  <Bound
                    as="div"
                    bindings={bindings}
                    {...{ id: "sel-meter-fill", className: "charge-bar-fill" }}
                  ></Bound>
                </div>
              </Bound>
              <Bound
                as="div"
                bindings={bindings}
                {...{
                  id: "sel-actions",
                  className: "sel-actions bay-action-grid",
                }}
              ></Bound>
            </div>
          </div>
        </Bound>
      </div>
    </Bound>
  );
}
