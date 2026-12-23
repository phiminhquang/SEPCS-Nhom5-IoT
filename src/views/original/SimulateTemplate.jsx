import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function SimulateTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{
        id: "page-simulate",
        className: "page-view",
        "data-page": "simulate",
      }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <div {...{}}>
            <h1 {...{}}>{"Mô phỏng"}</h1>
            <span {...{ className: "sim-page-sub mono" }}>
              {"Chọn ô trên sơ đồ hoặc bảng điều khiển để thử kịch bản tức thì"}
            </span>
          </div>
          <Bound
            as="button"
            bindings={bindings}
            {...{
              type: "button",
              id: "btn-sim-exit",
              className: "btn btn-outline btn-sm",
            }}
          >
            {"Thoát mô phỏng"}
          </Bound>
        </div>
        <div {...{ className: "sim-layout" }}>
          <div {...{ className: "nv-panel sim-preview-panel" }}>
            <div {...{ className: "panel-bar" }}>
              <div {...{ className: "sim-stage-title" }}>
                <h2 {...{}}>{"Xem trước trực tiếp"}</h2>
                <Bound
                  as="span"
                  bindings={bindings}
                  {...{
                    id: "sim-target-pill",
                    className: "sim-target-pill mono",
                  }}
                >
                  {"Mục tiêu: Ô 1 (A01)"}
                </Bound>
              </div>
              <Bound
                as="span"
                bindings={bindings}
                {...{ id: "sim-status-tag", className: "status-pill is-ok" }}
              >
                {"Bình thường"}
              </Bound>
            </div>
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "sim-pccc-banner",
                className: "stale-banner is-err",
                role: "alert",
                hidden: true,
              }}
            >
              {
                "\n              CẢNH BÁO PCCC: NGUY CƠ CHÁY NỔ PIN EV — ĐÃ CẮT RELAY\n            "
              }
            </Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{
                id: "sim-preview-grid",
                className: "sim-preview-grid",
                "aria-label": "Xem trước 4 ô mô phỏng",
              }}
            ></Bound>
            <Bound
              as="div"
              bindings={bindings}
              {...{ id: "sim-log-line", className: "fusion-note mono" }}
            >
              {
                "\n              Chọn ô và tình huống bên dưới để xem thay đổi tức thì.\n            "
              }
            </Bound>
          </div>
          <div {...{ className: "sim-controls-grid" }}>
            <div {...{ className: "nv-panel sim-controls-panel sim-card" }}>
              <div {...{ className: "sim-block" }}>
                <div {...{ className: "sim-block-head" }}>
                  <h2 {...{}}>{"Mô phỏng theo ô"}</h2>
                  <span {...{ className: "sim-block-sub mono" }}>
                    {"A01–A04"}
                  </span>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>
                    {"Chọn ô mô phỏng"}
                  </span>
                  <div
                    {...{
                      className: "seg-group",
                      role: "group",
                      "aria-label": "Chọn ô mô phỏng",
                    }}
                  >
                    <Bound
                      as="button"
                      bindings={bindings}
                      id="sim-slot-all"
                      {...{
                        type: "button",
                        className: "seg-btn",
                        "data-sim-slot": "all",
                        "aria-pressed": "false",
                      }}
                    >
                      {"Tất cả"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      id="sim-slot-1"
                      {...{
                        type: "button",
                        className: "seg-btn is-active",
                        "data-sim-slot": "1",
                        "aria-pressed": "true",
                      }}
                    >
                      {"Ô 1"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      id="sim-slot-2"
                      {...{
                        type: "button",
                        className: "seg-btn",
                        "data-sim-slot": "2",
                        "aria-pressed": "false",
                      }}
                    >
                      {"Ô 2"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      id="sim-slot-3"
                      {...{
                        type: "button",
                        className: "seg-btn",
                        "data-sim-slot": "3",
                        "aria-pressed": "false",
                      }}
                    >
                      {"Ô 3"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      id="sim-slot-4"
                      {...{
                        type: "button",
                        className: "seg-btn",
                        "data-sim-slot": "4",
                        "aria-pressed": "false",
                      }}
                    >
                      {"Ô 4"}
                    </Bound>
                  </div>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>
                    {"1. Vị trí đỗ xe & Trạng thái sạc"}
                  </span>
                  <div {...{ className: "sim-btn-row-4" }}>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-muted",
                        "data-sim-align": "EMPTY",
                      }}
                    >
                      {"Trống"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-ok",
                        "data-sim-align": "ALIGNED",
                      }}
                    >
                      {"Đỗ đúng"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-warn",
                        "data-sim-align": "TILTED",
                      }}
                    >
                      {"Đỗ chéo"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-err",
                        "data-sim-align": "MISALIGNED",
                      }}
                    >
                      {"Đỗ lệch"}
                    </button>
                  </div>
                  <div {...{ className: "sim-btn-row-2" }}>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-ok",
                        "data-sim-cable": "CONNECTED",
                      }}
                    >
                      {"Cắm dây sạc"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-muted",
                        "data-sim-cable": "NONE",
                      }}
                    >
                      {"Rút dây sạc"}
                    </button>
                  </div>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>
                    {"2. An toàn PCCC khi sạc"}
                  </span>
                  <div {...{ className: "sim-btn-row-3" }}>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-ok",
                        "data-sim-thermal": "NORMAL",
                      }}
                    >
                      {"Bình thường"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-warn",
                        "data-sim-thermal": "WARN",
                      }}
                    >
                      {"Cảnh báo T°"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-err",
                        "data-sim-thermal": "DANGER",
                      }}
                    >
                      {"Nguy cơ cháy"}
                    </button>
                  </div>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>{"3. Kết nối"}</span>
                  <div {...{ className: "sim-conn-list" }}>
                    <div {...{ className: "sim-conn-row" }}>
                      <span {...{ className: "sim-conn-name" }}>
                        {"Cảm biến HC-SR04"}
                      </span>
                      <div {...{ className: "sim-conn-btns" }}>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-ok",
                            "data-sim-unit": "ultra:ok",
                          }}
                        >
                          {"Bình thường"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-err",
                            "data-sim-unit": "ultra:fault",
                          }}
                        >
                          {"Lỗi cảm biến"}
                        </button>
                      </div>
                    </div>
                    <div {...{ className: "sim-conn-row" }}>
                      <span {...{ className: "sim-conn-name" }}>
                        {"Cảm biến nhiệt độ"}
                      </span>
                      <div {...{ className: "sim-conn-btns" }}>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-ok",
                            "data-sim-unit": "temp:ok",
                          }}
                        >
                          {"Bình thường"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-err",
                            "data-sim-unit": "temp:fault",
                          }}
                        >
                          {"Lỗi cảm biến"}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <div {...{ className: "nv-panel sim-controls-panel sim-card" }}>
              <div {...{ className: "sim-block sim-block-stretch" }}>
                <div {...{ className: "sim-block-head" }}>
                  <h2 {...{}}>{"Mở rộng theo bãi"}</h2>
                  <span {...{ className: "sim-block-sub mono" }}>
                    {"Toàn bãi"}
                  </span>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>
                    {"1. An toàn PCCC cảm biến khí"}
                  </span>
                  <div {...{ className: "sim-btn-row-3" }}>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-ok",
                        "data-sim-gas": "NORMAL",
                      }}
                    >
                      {"Khí bình thường"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-warn",
                        "data-sim-gas": "WARN",
                      }}
                    >
                      {"Khí tăng (45%)"}
                    </button>
                    <button
                      {...{
                        type: "button",
                        className: "btn btn-outline btn-sm sim-err",
                        "data-sim-gas": "DANGER",
                      }}
                    >
                      {"Cháy/Khí (65%)"}
                    </button>
                  </div>
                  <Bound
                    as="button"
                    bindings={bindings}
                    {...{
                      type: "button",
                      id: "btn-sim-pccc",
                      className: "btn btn-pccc",
                    }}
                  >
                    {"BÁO ĐỘNG PCCC (CHÁY KHẨN CẤP)"}
                  </Bound>
                </div>
                <div {...{ className: "sim-group" }}>
                  <span {...{ className: "field-label" }}>{"2. Kết nối"}</span>
                  <div {...{ className: "sim-conn-list" }}>
                    <div {...{ className: "sim-conn-row" }}>
                      <span {...{ className: "sim-conn-name" }}>
                        {"Camera AI"}
                      </span>
                      <div {...{ className: "sim-conn-btns sim-conn-btns-3" }}>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-ok",
                            "data-sim-lot": "cam:ok",
                          }}
                        >
                          {"Bình thường"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-warn",
                            "data-sim-lot": "cam:occluded",
                          }}
                        >
                          {"Che camera"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-err",
                            "data-sim-lot": "cam:fault",
                          }}
                        >
                          {"Lỗi kết nối"}
                        </button>
                      </div>
                    </div>
                    <div {...{ className: "sim-conn-row" }}>
                      <Bound
                        as="span"
                        bindings={bindings}
                        {...{ id: "sim-esp-name", className: "sim-conn-name" }}
                      >
                        {"ESP32"}
                      </Bound>
                      <div {...{ className: "sim-conn-btns" }}>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-ok",
                            "data-sim-lot": "esp:ok",
                          }}
                        >
                          {"Đã nối"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-muted",
                            "data-sim-lot": "esp:off",
                          }}
                        >
                          {"Chưa nối"}
                        </button>
                      </div>
                    </div>
                    <div {...{ className: "sim-conn-row" }}>
                      <span {...{ className: "sim-conn-name" }}>
                        {"Cảm biến khí"}
                      </span>
                      <div {...{ className: "sim-conn-btns" }}>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-ok",
                            "data-sim-lot": "gas:ok",
                          }}
                        >
                          {"Bình thường"}
                        </button>
                        <button
                          {...{
                            type: "button",
                            className: "btn btn-outline btn-sm sim-err",
                            "data-sim-lot": "gas:fault",
                          }}
                        >
                          {"Lỗi cảm biến"}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
                <div {...{ className: "sim-group sim-io-group" }}>
                  <span {...{ className: "field-label" }}>
                    {"3. Phản hồi hệ thống tức thì"}
                  </span>
                  <div
                    {...{
                      className: "sim-io-grid",
                      "aria-label": "Trạng thái đầu ra tức thì",
                    }}
                  >
                    <div {...{ className: "sim-io-tile" }}>
                      <span {...{ className: "sim-io-k" }}>
                        {"Mức ưu tiên"}
                      </span>
                      <Bound
                        as="strong"
                        bindings={bindings}
                        {...{
                          id: "sim-io-prio",
                          className: "sim-io-v mono is-ok",
                        }}
                      >
                        {"P5"}
                      </Bound>
                    </div>
                    <div {...{ className: "sim-io-tile" }}>
                      <span {...{ className: "sim-io-k" }}>{"Relay sạc"}</span>
                      <Bound
                        as="strong"
                        bindings={bindings}
                        {...{
                          id: "sim-io-relay",
                          className: "sim-io-v mono is-ok",
                        }}
                      >
                        {"ĐÓNG"}
                      </Bound>
                    </div>
                    <div {...{ className: "sim-io-tile" }}>
                      <span {...{ className: "sim-io-k" }}>{"Quạt hút"}</span>
                      <Bound
                        as="strong"
                        bindings={bindings}
                        {...{ id: "sim-io-fan", className: "sim-io-v mono" }}
                      >
                        {"0%"}
                      </Bound>
                    </div>
                    <div {...{ className: "sim-io-tile" }}>
                      <span {...{ className: "sim-io-k" }}>{"Khí MQ-2"}</span>
                      <Bound
                        as="strong"
                        bindings={bindings}
                        {...{
                          id: "sim-io-gas",
                          className: "sim-io-v mono is-ok",
                        }}
                      >
                        {"12%"}
                      </Bound>
                    </div>
                  </div>
                </div>
                <Bound
                  as="div"
                  bindings={bindings}
                  {...{
                    id: "sim-notif-group",
                    className: "sim-group sim-notif-group",
                    "data-admin-only": "true",
                  }}
                >
                  <span {...{ className: "field-label" }}>
                    {"4. Gửi thử thông báo Popup (Chỉ Admin)"}
                  </span>
                  <p {...{ className: "sim-notif-note" }}>
                    {
                      "Kiểm tra thẻ Pop-up nổi ngay trên màn hình & thông báo gốc hệ điều hành theo ô mục tiêu đang chọn."
                    }
                  </p>
                  <div {...{ className: "sim-btn-row-3" }}>
                    <Bound
                      as="button"
                      bindings={bindings}
                      {...{
                        type: "button",
                        id: "btn-sim-notif-warn",
                        className: "btn btn-outline btn-sm sim-warn",
                        "data-sim-notif": "warn",
                      }}
                    >
                      {"Thử Popup cảnh báo"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      {...{
                        type: "button",
                        id: "btn-sim-notif-err",
                        className: "btn btn-outline btn-sm sim-err",
                        "data-sim-notif": "err",
                      }}
                    >
                      {"Thử Popup PCCC"}
                    </Bound>
                    <Bound
                      as="button"
                      bindings={bindings}
                      {...{
                        type: "button",
                        id: "btn-sim-notif-ok",
                        className: "btn btn-outline btn-sm sim-ok",
                        "data-sim-notif": "ok",
                      }}
                    >
                      {"Thử Popup sạc đầy"}
                    </Bound>
                  </div>
                </Bound>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Bound>
  );
}
