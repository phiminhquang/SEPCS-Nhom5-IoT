import { observationSchema, ackSchema } from "../validators/deviceProtocol.js";
import { reconciliationModel } from "../models/reconciliationModel.js";
import { config } from "../config/env.js";
export function createReconciliationService({
  model = reconciliationModel,
  enabled = config.reconcileEnabled,
  log = console.error,
  requestAck = null,
  retryMs = 5000,
} = {}) {
  let pending = null,
    acks = [],
    running = false,
    stopped = false,
    retry = null,
    lastError = 0,
    lastQuery = 0;
  async function drain() {
    if (running || stopped || !enabled || retry) return;
    running = true;
    try {
      while (!stopped && (acks.length || pending)) {
        const ack = acks[0],
          snapshot = ack ? null : pending;
        try {
          if (ack) {
            await model.ack(ack);
            acks.shift();
          } else {
            pending = null;
            await model.observe(snapshot);
            if (requestAck && model.pending && Date.now() - lastQuery >= 5000) {
              lastQuery = Date.now();
              for (const command of await model.pending())
                await requestAck(command);
            }
          }
        } catch (e) {
          if (snapshot && !pending) pending = snapshot;
          if (Date.now() - lastError > 30000) {
            log(
              "Đối soát chưa lưu được. Kiểm tra migration 008 và khóa server. Mã: " +
                (e.code || "NETWORK"),
            );
            lastError = Date.now();
          }
          retry = setTimeout(() => {
            retry = null;
            void drain();
          }, retryMs);
          retry.unref?.();
          break;
        }
      }
    } finally {
      running = false;
    }
  }
  return {
    enabled,
    observe(snapshot) {
      if (!enabled || !snapshot.online || snapshot.retained) return false;
      const parsed = observationSchema.validate(snapshot.payload, {
        convert: false,
      });
      if (parsed.error) return false;
      pending = parsed.value;
      void drain();
      return true;
    },
    ack(payload, retained = false) {
      if (!enabled || retained || acks.length >= 128) return false;
      const parsed = ackSchema.validate(payload, { convert: false });
      if (parsed.error) return false;
      acks.push(parsed.value);
      void drain();
      return true;
    },
    async idle() {
      while (running) await new Promise((r) => setTimeout(r, 1));
    },
    stop() {
      stopped = true;
      clearTimeout(retry);
    },
  };
}
