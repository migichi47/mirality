"use client";

import {
  getLeadersState,
  getServerLeadersState,
  subscribeLeaders,
  type LeadersState,
} from "@/lib/leader-store";
import { useSyncExternalStore } from "react";

export function useLeaders(): LeadersState {
  return useSyncExternalStore(subscribeLeaders, getLeadersState, getServerLeadersState);
}
