import { Router } from "express";
import { rateLimit } from "express-rate-limit";
import { authenticate } from "../middlewares/auth.js";
import { authOrigin } from "../middlewares/authOrigin.js";
import { parkingController } from "../controllers/parkingController.js";
import { createParkingService } from "../services/parkingService.js";
import { actions, guestActions } from "../validators/parking.js";
export function parkingRoutes(mqtt, makeModel) {
  const r = Router();
  const c = parkingController(createParkingService(mqtt, makeModel));
  const guestLimit = rateLimit({
    windowMs: 60 * 1000,
    limit: 30,
    standardHeaders: "draft-8",
    legacyHeaders: false,
    message: { error: "Bạn thao tác quá nhanh. Vui lòng thử lại sau." },
  });
  r.get("/public-summary", c.publicSummary);
  r.post("/misaligned-report", authOrigin, guestLimit, c.reportMisaligned);
  for (const action of guestActions)
    r.post("/guest/" + action, authOrigin, guestLimit, c.executeGuest(action));
  r.use(authenticate);
  r.get("/bootstrap", c.bootstrap);
  r.post("/target-soc", authOrigin, guestLimit, c.setTargetSoc);
  for (const action of actions) r.post("/" + action, c.execute(action));
  return r;
}
