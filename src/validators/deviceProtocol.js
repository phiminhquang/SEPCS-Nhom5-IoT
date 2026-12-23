import Joi from "joi";
export const bootId = Joi.string()
  .pattern(/^[a-f0-9]{32}$/)
  .required();
export const ackSchema = Joi.object({
  protocolVersion: Joi.number().valid(3).required(),
  commandId: Joi.string().guid().required(),
  deviceBootId: bootId,
  commandSeq: Joi.number()
    .integer()
    .min(1)
    .max(Number.MAX_SAFE_INTEGER)
    .required(),
  status: Joi.string()
    .valid("PROCESSED", "BOOT_MISMATCH", "STALE_COMMAND")
    .required(),
}).unknown(false);
export const observationSchema = Joi.object({
  protocolVersion: Joi.number().valid(3).required(),
  deviceBootId: bootId,
  deviceSeq: Joi.number()
    .integer()
    .min(1)
    .max(Number.MAX_SAFE_INTEGER)
    .required(),
  lastCommandSeq: Joi.number()
    .integer()
    .min(0)
    .max(Number.MAX_SAFE_INTEGER)
    .optional(),
  camOccluded: Joi.boolean(),
  slots: Joi.array()
    .length(4)
    .unique("id")
    .items(
      Joi.object({
        id: Joi.string().valid("A01", "A02", "A03", "A04").required(),
        status: Joi.string().valid("EMPTY", "PARKED", "CHARGING").required(),
        occupied: Joi.boolean().required(),
        chargePower: Joi.number().min(0).max(100).required(),
        ultraOk: Joi.boolean().required(),
        tempC: Joi.number().min(-55).max(125).allow(null),
        energy_kwh_total: Joi.number().min(0).allow(null),
      }).unknown(true),
    )
    .required(),
}).unknown(true);
