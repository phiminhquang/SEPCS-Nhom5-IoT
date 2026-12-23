import { Notyf } from "notyf";
import "notyf/notyf.min.css";

// Notyf accepts HTML
function escapeText(value) {
  return String(value).replace(
    /[&<>"']/g,
    (char) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[char],
  );
}
let instance;
function show(type, message) {
  instance ||= new Notyf({
    duration: 6500,
    dismissible: true,
    position: { x: "right", y: "top" },
    types: [
      { type: "success", background: "#4a7c00" },
      { type: "error", background: "#b91c1c", duration: 10000 },
    ],
  });
  return instance[type](escapeText(message));
}
export const notify = {
  success: (message) => show("success", message),
  error: (message) => show("error", message),
};
