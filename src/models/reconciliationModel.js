import { createClient } from "@supabase/supabase-js";
import { config } from "../config/env.js";
let client;
function db() {
  if (!config.serviceKey) throw Error("RECONCILIATION_KEY_MISSING");
  return (client ||= createClient(config.url, config.serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
    global: {
      fetch: (url, options) =>
        fetch(url, { ...options, signal: AbortSignal.timeout(10000) }),
    },
  }));
}
async function rpc(name, args) {
  const { data, error } = await db().rpc(name, args);
  if (error)
    throw Object.assign(Error("RECONCILIATION_DATABASE_ERROR"), {
      code: error.code,
    });
  return data;
}
export const reconciliationModel = {
  async pending() {
    const { data, error } = await db()
      .from("sepcs_device_commands")
      .select("id,target_boot_id,sent_command_seq")
      .is("ack_status", null)
      .not("target_boot_id", "is", null)
      .not("sent_command_seq", "is", null)
      .in("dispatch_state", ["SENDING", "PUBLISHED", "UNKNOWN"])
      .order("created_at", { ascending: true })
      .limit(32);
    if (error)
      throw Object.assign(Error("ACK_QUERY_FAILED"), { code: error.code });
    return data;
  },
  observe: (snapshot) =>
    rpc("sepcs_reconcile_device", { p_snapshot: snapshot }),
  ack: (ack) =>
    rpc("sepcs_record_device_ack", {
      p_id: ack.commandId,
      p_boot: ack.deviceBootId,
      p_status: ack.status,
      p_seq: ack.commandSeq,
    }),
};
