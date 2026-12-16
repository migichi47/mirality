"use client";

/**
 * Per-joint telemetry table (J1–J8). Values that the backend could not
 * measure render as "—" and the whole card is labelled by data source:
 * SIMULATED, PHYSICAL or UNAVAILABLE.
 */

import { useTelemetry } from "@/components/simulation/use-simulation";
import type { MeasurementState, MotorTelemetry, TelemetrySource } from "@/lib/mirality-api";
import { Activity } from "lucide-react";

const SOURCE_CONFIG: Record<TelemetrySource, { label: string; className: string }> = {
  simulated: {
    label: "SIMULATED",
    className: "border-gold/50 text-foreground",
  },
  physical: {
    label: "PHYSICAL HARDWARE",
    className: "border-primary/60 text-foreground",
  },
  unavailable: {
    label: "UNAVAILABLE",
    className: "border-border text-muted",
  },
};

function cell(value: number | null | undefined, digits = 3): string {
  return value === null || value === undefined ? "—" : value.toFixed(digits);
}

function availability(motor: MotorTelemetry, measurementState: MeasurementState): string {
  if (motor.position_rad === null) return "unavailable";
  if (!motor.responding) return measurementState === "stale" ? "stale" : "not responding";
  return "measured";
}

function jointStatus(motor: MotorTelemetry): string {
  if (motor.fault) return motor.fault;
  if (motor.enabled === null) return "unknown";
  return motor.enabled ? "torque enabled" : "torque disabled";
}

function MotorRow({ motor, measurementState }: { motor: MotorTelemetry; measurementState: MeasurementState }) {
  const dead = !motor.responding;
  return (
    <tr className={dead ? "opacity-50" : undefined}>
      <td className="py-2 pr-3 font-medium text-foreground">{motor.joint}</td>
      <td className="py-2 pr-3 text-right font-mono text-foreground">{cell(motor.position_rad)}</td>
      <td className="py-2 pr-3 text-right font-mono text-muted">{cell(motor.velocity_rad_s)}</td>
      <td className="py-2 pr-3 text-right font-mono text-muted">{cell(motor.torque_nm)}</td>
      <td className="py-2 pr-3 text-right font-mono text-muted">
        {cell(motor.temperature_mos_c, 1)}
      </td>
      <td className="py-2 pr-3 text-right font-mono text-muted">
        {availability(motor, measurementState)}
      </td>
      <td className="py-2 text-right font-mono text-muted">{jointStatus(motor)}</td>
    </tr>
  );
}

export function JointTelemetry() {
  const { online, telemetry, error } = useTelemetry();
  const source = telemetry?.source ?? "unavailable";
  const config = SOURCE_CONFIG[source];

  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Activity className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">Joint Telemetry</h2>
          <span
            className={`rounded border px-1 font-mono text-[10px] font-semibold leading-4 ${config.className}`}
          >
            {config.label}
          </span>
        </div>
        {telemetry?.captured_at && (
          <p className="font-mono text-[11px] text-muted">
            {new Date(telemetry.captured_at).toLocaleTimeString()}
          </p>
        )}
      </div>

      {!online && !telemetry && (
        <div className="mt-4 flex min-h-24 items-center justify-center rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-6">
          <p className="text-center text-xs leading-relaxed text-muted">
            {error ?? "Waiting for Mirality Core telemetry…"}
          </p>
        </div>
      )}

      {telemetry && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[30rem] text-xs">
            <thead>
              <tr className="border-b border-border text-left text-[10px] uppercase tracking-wide text-muted">
                <th className="py-1.5 pr-3 font-medium">Joint</th>
                <th className="py-1.5 pr-3 text-right font-medium">Pos (rad)</th>
                <th className="py-1.5 pr-3 text-right font-medium">Vel (rad/s)</th>
                <th className="py-1.5 pr-3 text-right font-medium">Torque (Nm)</th>
                <th className="py-1.5 pr-3 text-right font-medium">MOS (°C)</th>
                <th className="py-1.5 pr-3 text-right font-medium">Data</th>
                <th className="py-1.5 text-right font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {telemetry.motors.map((motor) => (
                <MotorRow key={motor.id} motor={motor} measurementState={telemetry.measurement_state} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
