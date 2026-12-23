export function buildEvCarSvg(mode, alignment) {
  const light = document.documentElement.dataset.theme === "light";
  if (mode === "EMPTY") {
    return (
      '<svg viewBox="0 0 44 72" width="44" height="72" aria-hidden="true">' +
      `<rect x="5" y="6" width="34" height="60" rx="4" fill="none" stroke="${light ? "#c4c9d1" : "#363636"}" stroke-width="1.5" stroke-dasharray="4 3"/>` +
      `<path d="M24 24 L17 37 H22 L20 48 L28 34 H23 Z" fill="none" stroke="${light ? "#8c939e" : "#5a5a5a"}" stroke-width="1.4" stroke-linejoin="round"/>` +
      "</svg>"
    );
  }
  const isBadAlign = alignment === "MISALIGNED" || alignment === "TILTED";
  const isConfirmOrRes = mode === "CONFIRMING" || mode === "RESERVED";
  const stroke =
    mode === "FAULT"
      ? light
        ? "#dc2626"
        : "#ff4d4f"
      : isBadAlign
        ? light
          ? "#d97706"
          : "#f5a623"
        : mode === "CHARGING"
          ? light
            ? "#4a7c00"
            : "#76b900"
          : isConfirmOrRes
            ? light
              ? "#0284c7"
              : "#38bdf8"
            : light
              ? "#4b5563"
              : "#cfcfcf";
  const fill =
    mode === "FAULT"
      ? light
        ? "#fee2e2"
        : "#2a1011"
      : isBadAlign
        ? light
          ? "#fef3c7"
          : "#241b0b"
        : mode === "CHARGING"
          ? light
            ? "#e4f3c8"
            : "#131f0a"
          : isConfirmOrRes
            ? light
              ? "#e0f2fe"
              : "#0b1c29"
            : light
              ? "#ffffff"
              : "#1e1e1e";
  const wheelFill = light ? "#6b7280" : "#444";
  const glassFill = light ? "#1f2937" : "#0d0d0d";
  const glassStroke = light ? "#4b5563" : "#3a3a3a";
  const lampFill = light ? "#76b900" : "#d6d6d6";
  const badge =
    mode === "CHARGING"
      ? `<path d="M23.5 29 L18.5 37 H22 L20.5 44 L26 35.5 H22.5 Z" fill="${light ? "#3f6f00" : "#76b900"}"/>`
      : mode === "FAULT"
        ? `<path d="M18 32 L26 40 M26 32 L18 40" stroke="${light ? "#dc2626" : "#ff4d4f"}" stroke-width="2" stroke-linecap="square"/>`
        : isBadAlign
          ? `<path d="M22 31 V37 M22 40.5 V41.5" stroke="${light ? "#d97706" : "#f5a623"}" stroke-width="2.2" stroke-linecap="round"/>`
          : isConfirmOrRes
            ? `<circle cx="22" cy="36" r="4.5" fill="none" stroke="${light ? "#0284c7" : "#38bdf8"}" stroke-width="1.6"/>`
            : `<rect x="18" y="34" width="8" height="4" rx="1" fill="${light ? "#6b7280" : "#8a8a8a"}"/>`;

  return (
    '<svg viewBox="0 0 44 72" width="44" height="72" aria-hidden="true">' +
    `<rect x="4" y="13" width="3" height="10" rx="1" fill="${wheelFill}"/>` +
    `<rect x="37" y="13" width="3" height="10" rx="1" fill="${wheelFill}"/>` +
    `<rect x="4" y="49" width="3" height="10" rx="1" fill="${wheelFill}"/>` +
    `<rect x="37" y="49" width="3" height="10" rx="1" fill="${wheelFill}"/>` +
    `<rect x="7" y="5" width="30" height="62" rx="8" fill="${fill}" stroke="${stroke}" stroke-width="1.6"/>` +
    `<path d="M12 18 Q22 14 32 18 L30 27 Q22 25 14 27 Z" fill="${glassFill}" stroke="${glassStroke}" stroke-width="1"/>` +
    `<path d="M14 48 Q22 50 30 48 L31 56 Q22 59 13 56 Z" fill="${glassFill}" stroke="${glassStroke}" stroke-width="1"/>` +
    `<rect x="12" y="7" width="6" height="2" rx="1" fill="${lampFill}"/>` +
    `<rect x="26" y="7" width="6" height="2" rx="1" fill="${lampFill}"/>` +
    badge +
    "</svg>"
  );
}
