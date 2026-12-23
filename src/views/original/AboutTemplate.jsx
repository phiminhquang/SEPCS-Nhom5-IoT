import React from "react";
import Bound from "./Bound";
// Markup preserved from the original ZIP
export default function AboutTemplate({ bindings = {} }) {
  return (
    <Bound
      as="section"
      bindings={bindings}
      {...{ id: "page-about", className: "page-view", "data-page": "about" }}
    >
      <div {...{ className: "wrap" }}>
        <div {...{ className: "nv-panel about-hero" }}>
          <div {...{ className: "about-hero-copy" }}>
            <span {...{ className: "about-eyebrow mono" }}>
              {"SEPCS · SMART EV PARKING & CHARGING SAFETY"}
            </span>
            <h1 {...{}}>
              {"Bãi đỗ & Trạm sạc Xe điện Thông minh Giám sát An toàn 24/7"}
            </h1>
            <p {...{ className: "about-lead" }}>
              {"\n              Hệ thống IoT phân tầng "}
              <strong {...{}}>{"ESP32 Slave"}</strong>
              {
                " (xử lý biên cảm biến siêu âm HC-SR04, nhiệt độ DS18B20, khí gas MQ-2, barie tự động & bắt tay LAN với Camera AI) kết hợp "
              }
              <strong {...{}}>{"ESP8266 Master Gateway"}</strong>
              {
                " (ESP-NOW v2 hai chiều, màn hình OLED hiển thị số chỗ trống & cầu nối EMQX Cloud) đảm bảo cấp điện an toàn tuyệt đối theo thứ tự ưu tiên P0 → P5.\n            "
              }
            </p>
            <div {...{ className: "about-hero-actions" }}>
              <Bound
                as="button"
                bindings={bindings}
                {...{
                  type: "button",
                  id: "btn-about-go-parking",
                  className: "btn btn-nv",
                }}
              >
                {"Xem sơ đồ bãi đỗ →"}
              </Bound>
            </div>
          </div>
          <div {...{ className: "about-live-box" }}>
            <div {...{ className: "about-stat" }}>
              <span {...{ className: "kpi-label" }}>{"Ô trống hiện tại"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "ab-free", className: "kpi-val is-nv" }}
              >
                {"--/4"}
              </Bound>
            </div>
            <div {...{ className: "about-stat" }}>
              <span {...{ className: "kpi-label" }}>{"Trạng thái trạm"}</span>
              <Bound
                as="strong"
                bindings={bindings}
                {...{ id: "ab-state", className: "kpi-val" }}
              >
                {"An toàn"}
              </Bound>
            </div>
          </div>
        </div>
        <div {...{ className: "nv-panel" }}>
          <div {...{ className: "panel-bar" }}>
            <h2 {...{}}>{"Quy trình Đỗ & Sạc An toàn 3 Bước"}</h2>
            <span {...{ className: "mono text-muted" }}>
              {"Có xe → Đỗ đúng → Cắm súng sạc"}
            </span>
          </div>
          <div {...{ className: "about-grid-3" }}>
            <div {...{ className: "about-card" }}>
              <span {...{ className: "about-step mono" }}>{"01"}</span>
              <h3 {...{}}>{"Đỗ xe thẳng giữa vạch sơn"}</h3>
              <p {...{}}>
                {
                  "Cảm biến siêu âm xác nhận xe ổn định trong ô và Camera AI kiểm tra độ thẳng hàng. Nếu xe đỗ chéo hoặc lệch vạch, hệ thống tự động chụp ảnh cận cảnh nhắc điều chỉnh."
                }
              </p>
            </div>
            <div {...{ className: "about-card" }}>
              <span {...{ className: "about-step mono" }}>{"02"}</span>
              <h3 {...{}}>{"Cắm súng sạc vào cổng xe"}</h3>
              <p {...{}}>
                {
                  "Chỉ khi xe đã đỗ đúng vạch và Camera AI xác nhận phát hiện súng sạc cắm vào xe, trụ sạc mới cấp điện và kích hoạt đầu đo nhiệt độ giám sát liên tục."
                }
              </p>
            </div>
            <div {...{ className: "about-card" }}>
              <span {...{ className: "about-step mono" }}>{"03"}</span>
              <h3 {...{}}>{"Bảo vệ PCCC đa tầng P0 → P5"}</h3>
              <p {...{}}>
                {
                  "Tự động tăng tốc quạt thông gió 5 cấp theo nhiệt độ/khí gas và ngắt Relay tổng tức thì kèm còi cảnh báo khi phát hiện quá nhiệt, tốc độ tăng nhiệt bất thường hoặc rò khí."
                }
              </p>
            </div>
          </div>
        </div>
      </div>
    </Bound>
  );
}
