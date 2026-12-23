import React from "react";
export default function TemperatureChart({ rows, slotId }) {
  const values = rows
    .filter(
      (r) =>
        r.slot_id === slotId &&
        r.temp_c !== null &&
        Number.isFinite(Number(r.temp_c)),
    )
    .slice()
    .reverse();
  if (values.length < 2)
    return (
      <p className="muted">Cần ít nhất hai mẫu nhiệt độ để hiển thị biểu đồ.</p>
    );
  const width = 680,
    height = 220,
    padding = 32;
  const low = Math.floor(Math.min(...values.map((r) => Number(r.temp_c))) - 2);
  const high = Math.ceil(Math.max(...values.map((r) => Number(r.temp_c))) + 2);
  const points = values
    .map(
      (r, i) =>
        `${padding + (i / (values.length - 1)) * (width - padding * 2)},${height - padding - ((Number(r.temp_c) - low) / (high - low)) * (height - padding * 2)}`,
    )
    .join(" ");
  return (
    <figure className="chart">
      <figcaption>
        Nhiệt độ {slotId} · {values.length} mẫu gần nhất
      </figcaption>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Nhiệt độ ${slotId} từ ${low} đến ${high} độ C`}
      >
        <line
          x1={padding}
          y1={padding}
          x2={padding}
          y2={height - padding}
          stroke="#94a3b8"
        />
        <line
          x1={padding}
          y1={height - padding}
          x2={width - padding}
          y2={height - padding}
          stroke="#94a3b8"
        />
        <text x="0" y={padding + 4}>
          {high}°
        </text>
        <text x="0" y={height - padding + 4}>
          {low}°
        </text>
        <polyline
          fill="none"
          stroke="#087b66"
          strokeWidth="3"
          points={points}
        />
      </svg>
      <div className="chart-times">
        <span>
          {new Date(values[0].created_at).toLocaleTimeString("vi-VN")}
        </span>
        <span>
          {new Date(values.at(-1).created_at).toLocaleTimeString("vi-VN")}
        </span>
      </div>
    </figure>
  );
}
