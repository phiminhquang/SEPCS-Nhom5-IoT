function cell(value) {
  let text = value === null || value === undefined ? "" : String(value);
  if (typeof value === "string" && /^(?:[\s\uFEFF]*[=+@-]|[\t\r\n])/.test(text))
    text = "'" + text;
  return '"' + text.replace(/"/g, '""') + '"';
}
export function csv(rows) {
  if (!rows.length) return "\uFEFF";
  const columns = Object.keys(rows[0]);
  return (
    "\uFEFF" +
    [
      columns.map(cell).join(","),
      ...rows.map((row) => columns.map((key) => cell(row[key])).join(",")),
    ].join("\r\n")
  );
}
