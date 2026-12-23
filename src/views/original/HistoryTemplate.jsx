import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function HistoryTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{
        id: "page-history",
        className: "page-view",
        "data-page": "history",
      }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "page-head" }}>
          <div {...{}}>
            <Bound as="h1" bindings={bindings} {...{ id: "uh-page-title" }}>
              {"Lịch sử sạc"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "uh-account-sub", className: "uh-account-sub mono" }}
            >
              {"--"}
            </Bound>
          </div>
          <div {...{ className: "uh-head-actions" }}>
            <Bound
              as="select"
              bindings={bindings}
              {...{
                id: "uh-user-filter",
                className: "input uh-filter-select",
                "aria-label": "Lọc theo người dùng",
                hidden: true,
              }}
            >
              <option {...{ value: "ALL" }}>{"Tất cả người dùng"}</option>
            </Bound>
            <Bound
              as="select"
              bindings={bindings}
              {...{
                id: "uh-slot-filter",
                className: "input uh-filter-select",
                "aria-label": "Lọc theo ô sạc",
              }}
            >
              <option {...{ value: "ALL" }}>{"Tất cả ô (A01–A04)"}</option>
              <option {...{ value: "A01" }}>{"Ô A01"}</option>
              <option {...{ value: "A02" }}>{"Ô A02"}</option>
              <option {...{ value: "A03" }}>{"Ô A03"}</option>
              <option {...{ value: "A04" }}>{"Ô A04"}</option>
            </Bound>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-uh-refresh",
                className: "btn btn-outline btn-sm",
              }}
            >
              {"Làm mới"}
            </Bound>
          </div>
        </div>
        <div
          {...{
            className: "uh-kpi-grid",
            "aria-label": "Thống kê lịch sử sạc cá nhân",
          }}
        >
          <div {...{ className: "kpi-chip" }}>
            <span {...{ className: "kpi-label" }}>{"Phiên đã tải"}</span>
            <Bound
              as="strong"
              bindings={bindings}
              {...{ id: "uh-total", className: "kpi-val is-nv" }}
            >
              {"0"}
            </Bound>
          </div>
          <div {...{ className: "kpi-chip" }}>
            <span {...{ className: "kpi-label" }}>{"Phiên đang mở"}</span>
            <Bound
              as="strong"
              bindings={bindings}
              {...{ id: "uh-active", className: "kpi-val" }}
            >
              {"0"}
            </Bound>
          </div>
          <div {...{ className: "kpi-chip" }}>
            <span {...{ className: "kpi-label" }}>{"Điện năng ước tính"}</span>
            <Bound
              as="strong"
              bindings={bindings}
              {...{ id: "uh-energy", className: "kpi-val" }}
            >
              {"0.00 kWh"}
            </Bound>
          </div>
          <div {...{ className: "kpi-chip" }}>
            <span {...{ className: "kpi-label" }}>{"Thời lượng TB"}</span>
            <Bound
              as="strong"
              bindings={bindings}
              {...{ id: "uh-avg-dur", className: "kpi-val" }}
            >
              {"0p"}
            </Bound>
          </div>
        </div>
        <div {...{ className: "nv-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <Bound as="h2" bindings={bindings} {...{ id: "uh-panel-title" }}>
              {"Danh sách phiên sạc riêng"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "uh-sync-pill", className: "status-pill is-ok" }}
            >
              {"Sẵn sàng"}
            </Bound>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{ id: "uh-empty-box", className: "uh-empty-box" }}
          >
            <Bound as="p" bindings={bindings} {...{ id: "uh-empty-msg" }}>
              {
                "Chưa có phiên sạc nào được ghi cho tài khoản này. Khi bạn đang đăng nhập và bấm "
              }
              <strong {...{}}>{"Bắt đầu sạc"}</strong>
              {" tại trang "}
              <strong {...{}}>{"Bãi đỗ"}</strong>
              {", lịch sử sẽ tự động lưu riêng tại đây."}
            </Bound>
            <Bound
              as="button"
              bindings={bindings}
              {...{
                type: "button",
                id: "btn-uh-go-parking",
                className: "btn btn-nv btn-sm",
              }}
            >
              {"Đi tới Bãi đỗ →"}
            </Bound>
          </Bound>
          <Bound
            as="div"
            bindings={bindings}
            {...{ id: "uh-table-wrap", className: "table-wrap", hidden: true }}
          >
            <table {...{ className: "data-table uh-table" }}>
              <thead {...{}}>
                <tr {...{}}>
                  <Bound
                    as="th"
                    bindings={bindings}
                    {...{ id: "uh-col-turn", hidden: true }}
                  >
                    {"Lần"}
                  </Bound>
                  <th {...{}}>{"Thời gian"}</th>
                  <th {...{}}>{"Ô sạc"}</th>
                  <Bound as="th" bindings={bindings} {...{ id: "uh-col-soc" }}>
                    {"Mức pin"}
                  </Bound>
                  <Bound as="th" bindings={bindings} {...{ id: "uh-col-dur" }}>
                    {"Thời lượng"}
                  </Bound>
                  <Bound
                    as="th"
                    bindings={bindings}
                    {...{ id: "uh-col-energy" }}
                  >
                    {"Điện năng"}
                  </Bound>
                  <Bound as="th" bindings={bindings} {...{ id: "uh-col-temp" }}>
                    {"Nhiệt max"}
                  </Bound>
                  <th {...{}}>{"Trạng thái"}</th>
                </tr>
              </thead>
              <Bound
                as="tbody"
                bindings={bindings}
                {...{ id: "uh-table-body" }}
              ></Bound>
            </table>
          </Bound>
        </div>
        <Bound
          as="div"
          bindings={bindings}
          {...{
            id: "uh-slot-stats-panel",
            className: "nv-panel uh-slot-stats-panel",
          }}
        >
          <div {...{ className: "panel-bar" }}>
            <Bound
              as="h2"
              bindings={bindings}
              {...{ id: "uh-slot-stats-title" }}
            >
              {"Thống kê lượt sử dụng từng ô (A01–A04)"}
            </Bound>
            <Bound
              as="span"
              bindings={bindings}
              {...{ id: "uh-slot-stats-sub", className: "status-pill is-ok" }}
            >
              {"0 lượt"}
            </Bound>
          </div>
          <Bound
            as="div"
            bindings={bindings}
            {...{
              id: "uh-slot-stats-grid",
              className: "uh-slot-stats-grid",
              "aria-label": "Thống kê lượt sử dụng từng ô sạc",
            }}
          ></Bound>
        </Bound>
      </div>
    </Bound>
  );
}
