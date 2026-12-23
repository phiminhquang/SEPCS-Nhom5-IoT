import {
  guestParkingActionSchema,
  parkingActionSchema,
  slotIds,
} from "../validators/parking.js";
export function parkingController(service) {
  return {
    publicSummary: async (_, res) => res.json(await service.publicSummary()),
    reportMisaligned: async (req, res) => {
      const slotId = typeof req.body?.slotId === "string" ? req.body.slotId : "";
      if (!slotIds.includes(slotId))
        return res.status(400).json({ error: "Ô đỗ không hợp lệ" });
      const data = await service.reportMisaligned(slotId);
      res.status(200).json(data);
    },
    executeGuest: (action) => async (req, res) => {
      const result = guestParkingActionSchema
        .required()
        .validate(req.body, { convert: false });
      if (result.error)
        return res
          .status(400)
          .json({ error: "Ô đỗ hoặc mã yêu cầu không hợp lệ" });
      const data = await service.executeGuest(action, result.value);
      res.status(202).json(data);
    },
    bootstrap: async (req, res) => res.json(await service.bootstrap(req.token)),
    setTargetSoc: async (req, res) => {
      const slotId = typeof req.body?.slotId === "string" ? req.body.slotId : "";
      const targetSoc = Number(req.body?.targetSoc);
      if (!slotIds.includes(slotId) || ![80, 90, 100].includes(targetSoc))
        return res
          .status(400)
          .json({ error: "Chỉ hỗ trợ chọn ô A01–A04 và mốc pin 80, 90 hoặc 100%" });
      const data = await service.setTargetSoc(slotId, targetSoc, req.token);
      res.status(202).json(data);
    },
    execute: (action) => async (req, res) => {
      const result = parkingActionSchema
        .required()
        .validate(req.body, { convert: false });
      if (result.error)
        return res
          .status(400)
          .json({ error: "Ô đỗ, mã yêu cầu hoặc mức pin không hợp lệ" });
      const data = await service.execute(action, result.value, req.token);
      res.status(data.commandId ? 202 : 200).json(data);
    },
  };
}
