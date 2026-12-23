import Joi from "joi";
import { slotIds } from "./parking.js";
import { email } from "./auth.js";
export {
  loginSchema,
  signupSchema,
  refreshSchema,
  recoverySchema,
  callbackSchema,
  passwordSchema,
} from "./auth.js";
export const profileSchema = Joi.object({
  full_name: Joi.string().trim().max(120).allow("").required(),
  notify_email: Joi.boolean().required(),
  alert_email: email.allow("").required(),
  watched_slot: Joi.string()
    .valid("ALL", ...slotIds)
    .required(),
});
export const commandSchema = Joi.alternatives().try(
  Joi.object({ gate: Joi.string().valid("OPEN", "CLOSED").required() }),
  Joi.object({ gateMode: Joi.string().valid("AUTO").required() }), // Barie ve tu dong theo Camera
  Joi.object({ fanLevel: Joi.number().valid(-1, 0, 80, 100).required() }), // -1 = Tu dong (ESP32 tu chon theo nhiet/khi)
  Joi.object({ buzzer: Joi.string().valid("ON", "OFF").required() }),
  Joi.object({ relayMode: Joi.string().valid("ON", "OFF", "AUTO").required() }), // Relay tong D22 bat/tat thuong (khong P0)
  Joi.object({
    action: Joi.string().valid("emergency", "reset", "arm").required(),
  }),
  Joi.object({
    slotId: Joi.string()
      .valid(...slotIds)
      .required(),
    pillarState: Joi.string().valid("CHARGING", "STOP").required(),
  }),
);
const telemetrySlot = Joi.object({
  id: Joi.string()
    .valid(...slotIds)
    .required(),
  status: Joi.string().valid("EMPTY", "PARKED", "CHARGING").required(),
  occupied: Joi.boolean().required(),
  chargePower: Joi.number().min(0).max(100).required(),
}).unknown(true);
export const telemetrySchema = Joi.object({
  slots: Joi.array().items(telemetrySlot).length(4).unique("id").required(),
}).unknown(true);
export const historyQuerySchema = Joi.object({
  q: Joi.string().trim().max(100).allow("").default(""),
  slotId: Joi.string()
    .valid(...slotIds)
    .allow("")
    .default(""),
  from: Joi.string().isoDate().allow("").default(""),
  to: Joi.string().isoDate().allow("").default(""),
  limit: Joi.number().integer().min(1).max(100).default(50),
  offset: Joi.number().integer().min(0).max(100000).default(0),
}).custom((value, helpers) =>
  value.from && value.to && Date.parse(value.from) > Date.parse(value.to)
    ? helpers.error("any.invalid")
    : value,
);

export const reviewCommandSchema = Joi.object({
  commandId: Joi.string().guid().required(),
  expected: Joi.string().valid("QUEUED", "SENDING", "UNKNOWN").required(),
  note: Joi.string().trim().min(1).max(500).required(),
});

export const readAlertSchema = Joi.object({
  eventId: Joi.string()
    .pattern(/^[1-9][0-9]{0,18}$/)
    .required(),
});

export const usersQuerySchema = Joi.object({
  q: Joi.string().trim().max(100).allow("").default(""),
});
export const roleSchema = Joi.object({
  userId: Joi.string().guid().required(),
  role: Joi.string().valid("user", "admin").required(),
});

export const photoSchema = Joi.object({
  slotId: Joi.string()
    .valid(...slotIds)
    .required(),
  cleared: Joi.boolean().default(false),
  imageDataUrl: Joi.string()
    .max(2 * 1024 * 1024)
    .pattern(/^data:image\/(?:jpeg|png);base64,[A-Za-z0-9+/]+={0,2}$/)
    .allow(""),
  reason: Joi.string().max(1000),
  ts: Joi.number().integer().min(0),
}).unknown(true);

export const revokeSessionSchema = Joi.object({
  sessionId: Joi.string().guid().required(),
});
