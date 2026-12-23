import { history } from "../models/historyModel.js";
import { csv } from "../services/csvService.js";
export const list = (kind) => async (req, res) =>
  res.json(await history(kind, req.token, req.validated.query));
export const exportCsv = (kind) => async (req, res) => {
  const result = await history(kind, req.token, {
    ...req.validated.query,
    limit: 1000,
    offset: 0,
  });
  res.setHeader("Content-Type", "text/csv; charset=utf-8");
  res.setHeader(
    "Content-Disposition",
    `attachment; filename="sepcs-${kind}.csv"`,
  );
  res.send(csv(result.data));
};
