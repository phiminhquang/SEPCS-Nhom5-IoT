import { observationSchema } from "../validators/deviceProtocol.js";
import { telemetrySchema } from "../validators/schemas.js";
export { slotIds } from "../validators/parking.js";
export function createDeviceState(clock = Date.now) {
  let payload = null,
    receivedAt = null,
    lwt = "unknown",
    retained = false;
  let liveBoot = null,
    liveSequence = 0;
  const retiredBoots = new Set();
  return {
    ingest(value, metadata = {}) {
      const parsed = telemetrySchema
        .required()
        .validate(value, { convert: false });
      if (parsed.error) return false;
      if (value.protocolVersion !== undefined && value.protocolVersion !== 3)
        return false;
      if (value.protocolVersion === 3) {
        if (observationSchema.validate(value, { convert: false }).error)
          return false;
        if (!metadata.retained) {
          if (
            retiredBoots.has(value.deviceBootId) ||
            (value.deviceBootId === liveBoot && value.deviceSeq <= liveSequence)
          )
            return false;
          if (liveBoot && value.deviceBootId !== liveBoot)
            retiredBoots.add(liveBoot);
          liveBoot = value.deviceBootId;
          liveSequence = value.deviceSeq;
        }
      }
      payload = parsed.value;
      receivedAt = clock();
      retained = metadata.retained === true;
      if (!retained) lwt = "online";
      return true;
    },
    setLwt(value) {
      lwt = value;
    },
    snapshot() {
      return {
        payload,
        receivedAt,
        retained,
        online:
          !retained &&
          lwt === "online" &&
          receivedAt !== null &&
          clock() - receivedAt < 15000,
      };
    },
  };
}
