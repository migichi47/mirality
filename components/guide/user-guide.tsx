import {
  Activity,
  BookOpen,
  Bot,
  Camera,
  CircleCheck,
  ClipboardList,
  Cpu,
  Database,
  LayoutDashboard,
  Network,
  Settings,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

const WORKFLOW = [
  {
    step: "01",
    title: "Check overall status",
    href: "/dashboard",
    action: "Open Dashboard",
    body: "Confirm that the backend is reachable and inspect robot connection, KER, telemetry, diagnostics, and device readiness.",
  },
  {
    step: "02",
    title: "Verify required devices",
    href: "/device-setup",
    action: "Open Device Setup",
    body: "Use Refresh checks to verify KER, CAN-FD, follower motor feedback, cameras, controller capability, and recording prerequisites.",
  },
  {
    step: "03",
    title: "Choose the robot source",
    href: "/control-robot",
    action: "Open Control Robot",
    body: "Use the prominent Robot source control to select Simulation for MuJoCo control or Physical OpenArm for read-only measured hardware telemetry.",
  },
  {
    step: "04",
    title: "Record a demonstration",
    href: "/lerobot-record",
    action: "Open LeRobot Record",
    body: "Select the robot and cameras, validate the session, record the episode, then stop it to finalize a LeRobot dataset.",
  },
];

const MODES = [
  {
    name: "Simulation",
    value: "mujoco",
    available: "Available",
    body: "Runs the MuJoCo provider. Joint targets, gripper commands, reset, pause, and other simulation controls only affect the simulated robot.",
  },
  {
    name: "Physical OpenArm",
    value: "hardware",
    available: "Observation only",
    body: "Runs the physical provider and displays measured CAN STATE feedback. It does not enable torque or move the robot.",
  },
  {
    name: "Teleoperation",
    value: "physical control",
    available: "Unavailable",
    body: "Requires live KER encoder data, follower feedback, CAN-FD, and a verified follower controller. Mirality currently reports it unavailable instead of pretending control exists.",
  },
];

const DEVICE_CHECKS = [
  ["KER Leader", "USB identity, communication, encoder stream, frame freshness, and stream errors."],
  ["CAN-FD", "Adapter, interface existence, operational state, and real motor communication."],
  ["OpenArm Follower", "Expected motor IDs, responding motors, J1–J8 feedback, faults, and measurement freshness."],
  ["Cameras", "Configured aliases, the virtual arm render, plus every camera Windows reports. Windows-only cameras are listed but unavailable until passed through to WSL with usbipd."],
  ["Controller", "Whether a safe physical control path exists. It is currently unavailable."],
  ["Recording", "Camera frames, robot telemetry, writable storage, and the OpenCV/PyArrow backend."],
];

const TROUBLESHOOTING = [
  {
    title: "Device Setup says a device is not ready",
    body: "Press Refresh checks and read the failed check's message and hint. A USB device, UP CAN interface, or visible camera is not treated as ready until backend verification succeeds.",
  },
  {
    title: "Physical mode has no robot movement",
    body: "This is expected. The CAN observer is read-only. Physical joint sliders, torque, calibration, and teleoperation commands are intentionally unavailable until a verified controller exists.",
  },
  {
    title: "Camera preview is unavailable",
    body: "Check that the configured /dev/camera_* alias exists inside WSL and that the camera is not already exclusively owned by another process. Refresh camera discovery from Device Setup or LeRobot Record.",
  },
  {
    title: "A camera appears but Select is disabled",
    body: "The camera is visible to Windows but not to the WSL backend. The 'This computer's cameras' panel can still preview it live in the browser; to record it, attach it to WSL with usbipd-win (usbipd list / usbipd bind / usbipd attach), then refresh — it appears as a /dev/video* device and becomes selectable.",
  },
  {
    title: "Mode switch fails",
    body: "Stop any active recording first, then retry. A failed physical switch must not silently fall back to simulation; check the displayed backend error and CAN configuration.",
  },
  {
    title: "Recording location cannot be changed",
    body: "Use an absolute Linux/WSL path, confirm the folder is writable, and stop any active recording first. If MIRALITY_RECORDING_ROOT is set at backend startup, it will override the UI location after restart.",
  },
];

function GuideSection({ icon: Icon, title, children }: {
  icon: LucideIcon;
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center gap-2.5">
        <Icon className="size-4 text-muted" aria-hidden="true" />
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function InlineLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="font-medium text-primary hover:text-teal-hover">
      {children}
    </Link>
  );
}

export function UserGuide() {
  return (
    <div className="flex flex-col gap-6">
      <section className="rounded-2xl border border-primary/30 bg-primary/5 p-5">
        <div className="flex items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-primary/30 bg-primary/10">
            <BookOpen className="size-5 text-primary" aria-hidden="true" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-foreground">
              Mirality operator guide
            </h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted">
              Mirality is organized as a robotics workflow: monitor the workstation,
              verify devices, choose simulation or measured physical telemetry, then
              record synchronized demonstrations.
            </p>
          </div>
        </div>
      </section>

      <GuideSection icon={ClipboardList} title="Recommended workflow">
        <ol className="grid gap-3 lg:grid-cols-4">
          {WORKFLOW.map((item) => (
            <li key={item.step} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-primary">
                Step {item.step}
              </p>
              <h3 className="mt-2 text-sm font-semibold text-foreground">{item.title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-muted">{item.body}</p>
              <InlineLink href={item.href}>{item.action}</InlineLink>
            </li>
          ))}
        </ol>
      </GuideSection>

      <GuideSection icon={Cpu} title="Simulation, physical observation, and teleoperation">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[42rem] text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[10px] uppercase tracking-wide text-muted">
                <th className="pb-2 pr-4 font-medium">Mode</th>
                <th className="pb-2 pr-4 font-medium">Provider/API value</th>
                <th className="pb-2 pr-4 font-medium">Current capability</th>
                <th className="pb-2 font-medium">What it means</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {MODES.map((mode) => (
                <tr key={mode.name}>
                  <td className="py-3 pr-4 font-medium text-foreground">{mode.name}</td>
                  <td className="py-3 pr-4 font-mono text-xs text-muted">{mode.value}</td>
                  <td className="py-3 pr-4 text-xs font-medium text-foreground">{mode.available}</td>
                  <td className="py-3 text-xs leading-relaxed text-muted">{mode.body}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-4 rounded-xl border border-border bg-surface-2/60 p-4">
          <p className="text-xs font-semibold text-foreground">Switch modes from the UI</p>
          <p className="mt-1 text-xs leading-relaxed text-muted">
            Open <InlineLink href="/control-robot">Control Robot</InlineLink> and select
            Simulation or Physical OpenArm. The selector changes the backend provider.
          </p>
          <p className="mt-3 text-xs font-semibold text-foreground">Switch modes from the API</p>
          <pre className="mt-2 overflow-x-auto rounded-lg border border-border bg-background p-3 font-mono text-[11px] leading-relaxed text-muted">
{`curl -X POST http://127.0.0.1:8765/api/control/mode \\
  -H "Content-Type: application/json" \\
  -d '{"mode":"mujoco"}'

curl -X POST http://127.0.0.1:8765/api/control/mode \\
  -H "Content-Type: application/json" \\
  -d '{"mode":"hardware"}'`}
          </pre>
        </div>
      </GuideSection>

      <GuideSection icon={Settings} title="What Device Setup verifies">
        <div className="grid gap-3 md:grid-cols-2">
          {DEVICE_CHECKS.map(([name, body]) => (
            <div key={name} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <h3 className="text-sm font-semibold text-foreground">{name}</h3>
              <p className="mt-2 text-xs leading-relaxed text-muted">{body}</p>
            </div>
          ))}
        </div>
        <p className="mt-4 rounded-xl border border-gold/40 bg-gold/10 px-4 py-3 text-xs leading-relaxed text-gold">
          Use Refresh checks after changing hardware. The button performs backend checks;
          it does not merely update frontend labels.
        </p>
      </GuideSection>

      <GuideSection icon={Bot} title="Operate the robot safely">
        <ul className="space-y-3 text-xs leading-relaxed text-muted">
          <li className="flex gap-2.5">
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
            <span>
              In Simulation mode, use the existing MuJoCo controls for joint targets,
              gripper actions, reset, pause, and preset actions.
            </span>
          </li>
          <li className="flex gap-2.5">
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
            <span>
              In Physical OpenArm mode, inspect measured position, velocity, torque,
              temperatures, faults, CAN state, and telemetry freshness.
            </span>
          </li>
          <li className="flex gap-2.5">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-gold" aria-hidden="true" />
            <span>
              Physical teleoperation is disabled until a verified follower controller is
              integrated. Starting it intentionally returns HTTP 409.
            </span>
          </li>
          <li className="flex gap-2.5">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-gold" aria-hidden="true" />
            <span>
              Mirality never enables torque, calibrates, zeroes joints, clears faults,
              writes motor parameters, or starts a competing CAN reader.
            </span>
          </li>
        </ul>
      </GuideSection>

      <GuideSection icon={Camera} title="Use cameras and record LeRobot datasets">
        <ol className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {[
            "Open LeRobot Record and confirm the Local save location is a writable folder.",
            "Select the cameras and robot/device you want in the episode.",
            "Enter session, task, and dataset names, then choose the recording FPS.",
            "Validate prerequisites, then start recording.",
            "Stop the session to finalize parquet data, MP4 videos, and metadata.",
          ].map((step, index) => (
            <li key={step} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-primary">
                {String(index + 1).padStart(2, "0")}
              </p>
              <p className="mt-2 text-xs leading-relaxed text-muted">{step}</p>
            </li>
          ))}
        </ol>
        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {[
            ["Session name", "Display label for this recording session in the Mirality UI. It helps identify an attempt but is not the dataset folder or LeRobot task."],
            ["Task", "The semantic instruction for the demonstration, such as 'pick and place'. It is written to the dataset's task metadata and episode rows."],
            ["Device", "The robot-state source. In MuJoCo mode this is OpenArm MuJoCo; in hardware mode it is OpenArm Follower measured telemetry."],
            ["Dataset name", "The dataset folder name under the configured recording root. Reusing a name appends a new episode to that dataset."],
            ["FPS", "The synchronized sampling rate for robot-state rows and output videos. It is not necessarily each camera's hardware frame rate."],
          ].map(([name, body]) => (
            <div key={name} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <h3 className="text-sm font-semibold text-foreground">{name}</h3>
              <p className="mt-2 text-xs leading-relaxed text-muted">{body}</p>
            </div>
          ))}
        </div>
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          <div className="rounded-xl border border-border bg-surface-2/60 p-4">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <Database className="size-4 text-muted" aria-hidden="true" />
              Dataset output
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-muted">
              Each episode writes one parquet file plus one MP4 per selected camera under
              the configured recording root. Metadata includes task, episode, feature,
              frame-count, and statistics files.
            </p>
            <p className="mt-3 text-xs font-semibold text-foreground">Local save location</p>
            <p className="mt-2 text-xs leading-relaxed text-muted">
              The Local save location card shows the effective WSL/Linux folder, the
              next dataset path, writable state, and free space. Press Browse… to
              navigate the backend filesystem — shortcuts include Home, Windows
              Desktop, and the C: drive — create a folder if needed, choose
              “Use this folder”, then Apply location. Leave “Remember this
              location” checked to restore it on the next backend start.
            </p>
            <pre className="mt-2 overflow-x-auto rounded-lg border border-border bg-background p-3 font-mono text-[11px] text-muted">
{`MIRALITY_RECORDING_ROOT=/home/$USER/mirality-recordings ./run.sh serve`}
            </pre>
            <p className="mt-2 text-[11px] leading-relaxed text-muted">
              MIRALITY_RECORDING_ROOT is an optional startup override and wins over the
              saved UI preference. Datasets always remain local; Mirality does not upload them.
            </p>
          </div>
          <div className="rounded-xl border border-border bg-surface-2/60 p-4">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <Camera className="size-4 text-muted" aria-hidden="true" />
              Virtual arm camera
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-muted">
              The camera list always includes “Virtual arm (MuJoCo render)” —
              an offscreen render of the arm that follows live physics in
              simulation mode and measured joint feedback in hardware mode.
              Select it to record the arm visualization with no physical
              camera attached; it saves as
              observation.images.virtual_arm.
            </p>
          </div>
          <div className="rounded-xl border border-border bg-surface-2/60 p-4">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <Activity className="size-4 text-muted" aria-hidden="true" />
              Synchronization
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-muted">
              Recording samples the latest real camera frames and robot telemetry at the
              configured rate. Reused camera frames and reused robot samples are counted
              instead of being hidden; this is not hardware-lockstep synchronization.
            </p>
          </div>
        </div>
      </GuideSection>

      <GuideSection icon={Network} title="Understand common status labels">
        <dl className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {[
            ["Ready", "The backend verified all checks needed for that capability."],
            ["Connected", "The device communicates, but one or more readiness checks are incomplete."],
            ["Stale", "A stream exists, but the newest data is older than the configured freshness limit."],
            ["Unavailable", "The capability cannot be provided by the current backend provider."],
            ["Not detected", "The expected device or interface was not found."],
            ["Error", "A check failed; inspect the displayed error and hint."],
            ["Connecting", "The backend is establishing or verifying communication."],
            ["Not checked", "The check has not run yet or active probes are disabled."],
          ].map(([name, body]) => (
            <div key={name} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <dt className="text-sm font-semibold text-foreground">{name}</dt>
              <dd className="mt-2 text-xs leading-relaxed text-muted">{body}</dd>
            </div>
          ))}
        </dl>
      </GuideSection>

      <GuideSection icon={TriangleAlert} title="Troubleshooting">
        <div className="space-y-3">
          {TROUBLESHOOTING.map((item) => (
            <div key={item.title} className="rounded-xl border border-border bg-surface-2/60 p-4">
              <h3 className="text-sm font-semibold text-foreground">{item.title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-muted">{item.body}</p>
            </div>
          ))}
        </div>
      </GuideSection>

      <GuideSection icon={LayoutDashboard} title="Where advanced pages fit">
        <p className="text-xs leading-relaxed text-muted">
          The four operational pages remain primary. Calibration, leader-device detail,
          camera overview, datasets, network management, AI pages, administration,
          and API documentation remain under Advanced. Simulation controls live inside
          Control Robot. Use
          <InlineLink href="/api-documentation"> API Documentation </InlineLink>
          for endpoint-level integration details.
        </p>
      </GuideSection>
    </div>
  );
}
