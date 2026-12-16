"use client";

import {
  getKerState,
  getServerKerState,
  subscribeKer,
  type KerStoreState,
} from "@/lib/ker-store";
import { useSyncExternalStore } from "react";

export function useKer(): KerStoreState {
  return useSyncExternalStore(subscribeKer, getKerState, getServerKerState);
}
