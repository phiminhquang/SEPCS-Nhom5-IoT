import Joi from "joi";
export const slotIds = ["A01", "A02", "A03", "A04"];
export const parkingActionSchema = Joi.object({
  slotId: Joi.string()
    .valid(...slotIds)
    .required(),
  requestId: Joi.string().guid().required(),
  targetSoc: Joi.number().integer().valid(80, 90, 100).default(100),
}).unknown(false);
export const guestParkingActionSchema = Joi.object({
  slotId: Joi.string()
    .valid(...slotIds)
    .required(),
  requestId: Joi.string().guid().required(),
}).unknown(false);
export const actions = ["start-session", "stop-charge", "finish-session"];
export const guestActions = ["start-session", "stop-charge"];
