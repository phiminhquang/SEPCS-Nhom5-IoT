import { useSyncExternalStore } from "react";
import { getSession, subscribeSession, getAuthStatus } from "../services/api";
export function useSession() {
  return useSyncExternalStore(subscribeSession, getSession);
}

export function useAuthStatus() {
  return useSyncExternalStore(subscribeSession, getAuthStatus);
}
