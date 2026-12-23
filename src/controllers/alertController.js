import { alertModel } from "../models/alertModel.js";
export async function alerts(req, res) {
  res.json({ data: await alertModel.list(req.token) });
}
export async function readAlert(req, res) {
  await alertModel.read(req.token, req.body.eventId);
  res.json({ ok: true });
}
