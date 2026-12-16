"use client";

import {
  getDeviceReadinessState,
  getServerDeviceReadinessState,
  subscribeDeviceReadiness,
  type DeviceReadinessStoreState,
} from "@/lib/device-store";
import { useSyncExternalStore } from "react";

export function useDeviceReadiness(): DeviceReadinessStoreState {
  return useSyncExternalStore(
    subscribeDeviceReadiness,
    getDeviceReadinessState,
    getServerDeviceReadinessState,
  );
}
