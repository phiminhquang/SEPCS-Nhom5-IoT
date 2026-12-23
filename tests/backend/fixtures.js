export const ids = ["A01", "A02", "A03", "A04"];
export function telemetry(overrides = {}) {
  return {
    state: "NORMAL",
    priorityLevel: "P5",
    latched: false,
    camFusion: true,
    camOccluded: false,
    slots: ids.map((id) => ({
      id,
      status: "EMPTY",
      occupied: false,
      chargePower: 0,
      tempC: 25,
      tempOk: true,
      ultraOk: true,
      alignment: "NONE",
      cable: "NONE",
    })),
    ...overrides,
  };
}
export function parkedTelemetry() {
  const value = telemetry();
  Object.assign(value.slots[0], {
    occupied: true,
    status: "PARKED",
    alignment: "ALIGNED",
    cable: "CONNECTED",
  });
  return value;
}
