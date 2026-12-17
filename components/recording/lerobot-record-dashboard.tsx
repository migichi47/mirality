"use client";

import {
  cameraPreviewUrl,
  createRecordingSession,
  fetchRecordingDevices,
  fetchRecordingHistory,
  fetchRecordingRoot,
  fetchRecordingSessions,
  startRecordingSession,
  stopRecordingSession,
  validateRecordingSession,
  type CameraDevice,
  type DatasetHistoryEntry,
  type RecordingDevicesResponse,
  type RecordingRootStatus,
  type RecordingSession,
  type RecordingValidation,
} from "@/lib/mirality-api";
import {
  Camera,
  CircleAlert,
  CircleCheck,
  Database,
  FolderOpen,
  Play,
  RefreshCw,
  Square,
  Video,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

function fmtTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString();
}

function fmtDuration(seconds: number): string {
  if (!Number.isFinite(seconds)) return "—";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function fmtBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "unknown";
  return `${(bytes / (1024 ** 3)).toFixed(2)} GiB`;
}

function joinLocalPath(root: string, child: string): string {
  return `${root.replace(/\/+$/, "")}/${child}`;
}

function statusClass(state: string): string {
  if (state === "recording" || state === "ready" || state === "complete") return "border-primary/50 bg-primary/10 text-primary";
  if (state === "failed" || state === "error") return "border-red-500/40 bg-red-500/10 text-red-500";
  return "border-border bg-surface-2 text-muted";
}

function CameraCard({ camera, selected, onToggle }: {
  camera: CameraDevice;
  selected: boolean;
  onToggle: (id: string) => void;
}) {
  const [previewFailed, setPreviewFailed] = useState(false);
  const showPreview = camera.present && !previewFailed;
  return (
    <article className="overflow-hidden rounded-2xl border border-border bg-surface">
      <div className="flex items-start justify-between gap-3 p-4 pb-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">{camera.name}</h3>
          <p className="mt-0.5 font-mono text-[11px] text-muted">{camera.role} · {camera.stable_id ?? camera.id}</p>
        </div>
        <label className="flex items-center gap-2 text-xs font-medium text-foreground">
          <input
            type="checkbox"
            checked={selected}
            disabled={!camera.present}
            onChange={() => onToggle(camera.id)}
            className="size-4 accent-[var(--color-primary)] disabled:opacity-40"
          />
          Select
        </label>
      </div>
      <div className="relative aspect-video border-y border-border bg-black">
        {showPreview ? (
          <img
            src={camera.preview_url ? `${process.env.NEXT_PUBLIC_MIRALITY_API_URL ?? "http://127.0.0.1:8765"}${camera.preview_url}` : cameraPreviewUrl(camera.id)}
            alt={`${camera.name} live preview`}
            className="size-full object-contain"
            onError={() => setPreviewFailed(true)}
          />
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-2 px-4 text-center">
            <Video className="size-6 text-muted" aria-hidden="true" />
            <p className="text-xs font-medium text-muted">{camera.present ? "Preview unavailable" : "Camera unavailable"}</p>
            <p className="break-all font-mono text-[10px] text-muted">{camera.device_path ?? camera.stable_id ?? camera.id}</p>
          </div>
        )}
      </div>
      <dl className="grid grid-cols-4 gap-2 p-4 text-xs">
        <div><dt className="text-muted">State</dt><dd className="mt-0.5 font-medium text-foreground">{camera.state}</dd></div>
        <div><dt className="text-muted">Stream</dt><dd className="mt-0.5 font-medium text-foreground">{camera.streaming ? "Live" : "Idle"}</dd></div>
        <div><dt className="text-muted">Resolution</dt><dd className="mt-0.5 font-medium text-foreground">{camera.width && camera.height ? `${camera.width}×${camera.height}` : "—"}</dd></div>
        <div><dt className="text-muted">FPS</dt><dd className="mt-0.5 font-medium text-foreground">{camera.fps?.toFixed(1) ?? "—"}</dd></div>
      </dl>
      {camera.error && <p className="border-t border-border px-4 py-2 text-xs text-red-500">{camera.error}</p>}
    </article>
  );
}

function BrowserCameraPanel() {
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  useEffect(() => {
    streamRef.current = stream;
    if (videoRef.current) videoRef.current.srcObject = stream;
  }, [stream]);

  useEffect(() => () => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, []);

  const enable = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("this browser cannot access local cameras (needs localhost or HTTPS)");
      return;
    }
    setBusy(true); setError(null);
    try {
      const initial = await navigator.mediaDevices.getUserMedia({ video: true });
      const list = (await navigator.mediaDevices.enumerateDevices())
        .filter((device) => device.kind === "videoinput");
      setDevices(list);
      const activeId = initial.getVideoTracks()[0]?.getSettings().deviceId ?? "";
      setDeviceId(activeId || list[0]?.deviceId || "");
      setStream(initial);
    } catch (err) {
      setError(err instanceof Error ? err.message : "camera permission was denied");
    } finally { setBusy(false); }
  };

  const switchCamera = async (id: string) => {
    setDeviceId(id);
    setBusy(true); setError(null);
    try {
      stream?.getTracks().forEach((track) => track.stop());
      setStream(await navigator.mediaDevices.getUserMedia({
        video: { deviceId: { exact: id } },
      }));
    } catch (err) {
      setStream(null);
      setError(err instanceof Error ? err.message : "could not open this camera");
    } finally { setBusy(false); }
  };

  return (
    <div className="rounded-2xl border border-dashed border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">This computer&rsquo;s cameras</h3>
          <p className="mt-0.5 text-xs text-muted">
            Live browser preview of cameras Windows exposes to this device. Preview only — to record one,
            pass it through to WSL with usbipd so it appears as a backend camera above.
          </p>
        </div>
        {stream && devices.length > 1 && (
          <select
            value={deviceId}
            disabled={busy}
            onChange={(event) => void switchCamera(event.target.value)}
            className="rounded-lg border border-border bg-surface-2 px-2.5 py-1.5 text-xs text-foreground"
          >
            {devices.map((device, index) => (
              <option key={device.deviceId || index} value={device.deviceId}>
                {device.label || `Camera ${index + 1}`}
              </option>
            ))}
          </select>
        )}
      </div>
      {stream ? (
        <video ref={videoRef} autoPlay playsInline muted
          className="mt-3 aspect-video w-full rounded-xl border border-border bg-black object-contain" />
      ) : (
        <div className="mt-3 flex flex-col items-center gap-2 rounded-xl border border-border bg-surface-2/60 px-4 py-6">
          <Video className="size-6 text-muted" aria-hidden="true" />
          <button type="button" disabled={busy} onClick={() => void enable()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-semibold text-foreground disabled:opacity-50">
            <Camera className="size-3.5" /> {busy ? "Requesting permission…" : "Enable camera preview"}
          </button>
          <p className="text-center text-[11px] text-muted">
            The browser asks for camera permission once; the list then shows the same cameras as Windows Settings.
          </p>
        </div>
      )}
      {error && <p className="mt-2 text-xs text-red-500">{error}</p>}
      {stream && devices.length <= 1 && (
        <p className="mt-2 text-[11px] text-muted">
          {devices[0]?.label ? `Previewing: ${devices[0].label}` : "One camera detected."}
        </p>
      )}
    </div>
  );
}

function ValidationPanel({ validation }: { validation: RecordingValidation | null }) {
  if (!validation) return null;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <h2 className="text-sm font-semibold text-foreground">Recording validation</h2>
      <ul className="mt-4 space-y-2">
        {validation.checks.map((check) => (
          <li key={check.id} className="rounded-xl border border-border bg-surface-2/60 px-3 py-2">
            <div className="flex items-center gap-2">
              {check.status === "pass"
                ? <CircleCheck className="size-3.5 text-primary" />
                : <CircleAlert className="size-3.5 text-red-500" />}
              <p className="text-xs font-medium text-foreground">{check.label}</p>
              <span className="ml-auto font-mono text-[10px] uppercase text-muted">{check.status}</span>
            </div>
            <p className="mt-1 text-xs text-muted">{check.message}{check.error ? ` — ${check.error}` : ""}</p>
          </li>
        ))}
      </ul>
      {validation.warnings.length > 0 && (
        <div className="mt-3 rounded-xl border border-gold/50 bg-gold/10 px-3 py-2 text-xs leading-relaxed text-gold">
          {validation.warnings.map((warning) => <p key={warning}>{warning}</p>)}
        </div>
      )}
    </section>
  );
}

function SessionCard({ session, onStop, busy }: {
  session: RecordingSession;
  onStop: (id: string) => void;
  busy: boolean;
}) {
  return (
    <article className="rounded-xl border border-border bg-surface-2/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">{session.name}</h3>
          <p className="mt-0.5 font-mono text-[11px] text-muted">
            episode {session.episode_index ?? "pending"} · {session.dataset_name}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusClass(session.state)}`}>
            {session.state}
          </span>
          {(session.state === "recording" || session.state === "stopping") && (
            <button type="button" disabled={busy} onClick={() => onStop(session.id)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/50 bg-red-500/10 px-3 py-1.5 text-xs font-semibold text-red-500 disabled:opacity-50">
              <Square className="size-3.5" /> Stop
            </button>
          )}
        </div>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <div><dt className="text-muted">Duration</dt><dd className="font-medium text-foreground">{fmtDuration(session.duration_s)}</dd></div>
        <div><dt className="text-muted">Frames</dt><dd className="font-medium text-foreground">{session.frames_written}</dd></div>
        <div><dt className="text-muted">Cameras</dt><dd className="font-medium text-foreground">{session.camera_ids.length}</dd></div>
        <div><dt className="text-muted">Started</dt><dd className="font-medium text-foreground">{fmtTime(session.started_at)}</dd></div>
      </dl>
      {session.state === "recording" && (
        <p className="mt-3 inline-flex items-center gap-2 rounded-full border border-red-500/50 bg-red-500/10 px-3 py-1 text-xs font-semibold text-red-500">
          <span className="size-2 animate-pulse rounded-full bg-red-500" /> Recording synchronized robot/camera data
        </p>
      )}
      {session.error && <p className="mt-3 text-xs text-red-500">{session.error}</p>}
      {session.warnings.length > 0 && (
        <p className="mt-3 text-xs text-gold">{session.warnings.join(" · ")}</p>
      )}
    </article>
  );
}

export function LeRobotRecordDashboard() {
  const [devices, setDevices] = useState<RecordingDevicesResponse | null>(null);
  const [recordingRoot, setRecordingRoot] = useState<RecordingRootStatus | null>(null);
  const [sessions, setSessions] = useState<RecordingSession[]>([]);
  const [history, setHistory] = useState<DatasetHistoryEntry[]>([]);
  const [selectedCameras, setSelectedCameras] = useState<string[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [name, setName] = useState("openarm demonstration");
  const [task, setTask] = useState("pick and place");
  const [datasetName, setDatasetName] = useState("openarm_demonstrations");
  const [fps, setFps] = useState(10);
  const [session, setSession] = useState<RecordingSession | null>(null);
  const [validation, setValidation] = useState<RecordingValidation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const [deviceResponse, sessionResponse, historyResponse, rootResponse] = await Promise.all([
          fetchRecordingDevices(), fetchRecordingSessions(), fetchRecordingHistory(), fetchRecordingRoot(),
        ]);
        if (cancelled) return;
        setDevices(deviceResponse);
        setRecordingRoot(rootResponse);
        setSessions(sessionResponse.sessions);
        setHistory(historyResponse.datasets);
        setError(null);
        if (!deviceId && deviceResponse.robots[0]) setDeviceId(deviceResponse.robots[0].id);
        setSelectedCameras((current) => current.length ? current : deviceResponse.cameras
          .filter((camera) => camera.configured && camera.present)
          .map((camera) => camera.id));
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "recording devices unavailable");
      }
    };
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [deviceId]);

  useEffect(() => {
    if (!session || session.state === "completed" || session.state === "failed") return;
    const timer = setInterval(async () => {
      try {
        const response = await fetchRecordingSessions();
        const next = response.sessions.find((item) => item.id === session.id);
        if (next) setSession(next);
      } catch {
        // polling keeps the last real backend state
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [session]);

  const cameras = useMemo(() => devices?.cameras ?? [], [devices]);
  const selectedRobot = devices?.robots.find((robot) => robot.id === deviceId) ?? null;
  const datasetPathPreview = recordingRoot?.root
    ? joinLocalPath(recordingRoot.root, datasetName || "<dataset>")
    : "checking local save location";

  const toggleCamera = (id: string) => {
    setSelectedCameras((current) => current.includes(id)
      ? current.filter((item) => item !== id)
      : [...current, id]);
  };

  const create = async () => {
    setBusy(true); setError(null); setValidation(null);
    try {
      const next = await createRecordingSession({
        name, task, device_id: deviceId,
        camera_ids: selectedCameras,
        dataset_name: datasetName,
        fps,
      });
      setSession(next);
      setSessions((current) => [next, ...current.filter((item) => item.id !== next.id)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "session creation failed");
    } finally { setBusy(false); }
  };

  const validate = async () => {
    if (!session) return;
    setBusy(true); setError(null);
    try {
      const result = await validateRecordingSession(session.id);
      setValidation(result);
      const refreshed = await fetchRecordingSessions();
      setSessions(refreshed.sessions);
      setSession(refreshed.sessions.find((item) => item.id === session.id) ?? session);
    } catch (err) { setError(err instanceof Error ? err.message : "validation failed"); }
    finally { setBusy(false); }
  };

  const start = async () => {
    if (!session) return;
    setBusy(true); setError(null);
    try {
      const next = await startRecordingSession(session.id);
      setSession(next);
      setSessions((current) => [next, ...current.filter((item) => item.id !== next.id)]);
    } catch (err) { setError(err instanceof Error ? err.message : "recording could not start"); }
    finally { setBusy(false); }
  };

  const stop = async (sessionId: string) => {
    setBusy(true); setError(null);
    try {
      const next = await stopRecordingSession(sessionId);
      setSession((current) => current?.id === next.id ? next : current);
      setSessions((current) => current.map((item) => item.id === next.id ? next : item));
      const historyResponse = await fetchRecordingHistory();
      setHistory(historyResponse.datasets);
    } catch (err) { setError(err instanceof Error ? err.message : "recording could not stop"); }
    finally { setBusy(false); }
  };

  return (
    <div className="flex flex-col gap-6">
      <p className="-mt-2 text-sm text-muted">
        Record synchronized real camera video and robot telemetry as LeRobot v2.1 episodes.
      </p>

      {error && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-500">
          {error}
        </p>
      )}

      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <FolderOpen className="mt-0.5 size-4 text-muted" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-semibold text-foreground">Local save location</h2>
              <p className="mt-0.5 text-xs text-muted">
                Episodes are written to local disk on the machine running Mirality Core; they are not uploaded to a cloud service.
              </p>
            </div>
          </div>
          <span className="rounded-full border border-border bg-surface-2 px-2.5 py-1 text-xs font-semibold text-foreground">
            Fixed location
          </span>
        </div>
        <dl className="mt-4 grid gap-3 rounded-xl border border-border bg-surface-2/60 p-3 text-xs sm:grid-cols-2 xl:grid-cols-4">
          <div>
            <dt className="text-muted">Save folder</dt>
            <dd className="mt-1 break-all font-mono font-medium text-foreground">{recordingRoot?.root ?? "checking"}</dd>
          </div>
          <div>
            <dt className="text-muted">Next dataset</dt>
            <dd className="mt-1 break-all font-mono font-medium text-foreground">{datasetPathPreview}</dd>
          </div>
          <div>
            <dt className="text-muted">Writable</dt>
            <dd className="mt-1 font-medium text-foreground">
              {recordingRoot ? (recordingRoot.writable ? "Yes" : "No") : "Checking"}
            </dd>
          </div>
          <div>
            <dt className="text-muted">Free space</dt>
            <dd className="mt-1 font-medium text-foreground">
              {recordingRoot ? fmtBytes(recordingRoot.free_bytes) : "Checking"}
            </dd>
          </div>
        </dl>
        <p className="mt-3 text-xs leading-relaxed text-muted">
          Every recording is stored under this fixed backend folder so episodes are always found
          in one place. Watch finished episodes on the Recordings page.
        </p>
      </section>

      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Database className="size-4 text-muted" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-semibold text-foreground">Recording configuration</h2>
              <p className="mt-0.5 text-xs text-muted">
                Dataset root: <span className="font-mono">{devices?.dataset_root ?? "checking"}</span>
              </p>
            </div>
          </div>
          <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${devices?.recording_backend_available ? "border-primary/50 bg-primary/10 text-primary" : "border-red-500/40 bg-red-500/10 text-red-500"}`}>
            {devices ? (devices.recording_backend_available ? "Backend ready" : "Backend unavailable") : "Checking"}
          </span>
        </div>
        {devices?.recording_backend_error && (
          <p className="mt-3 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">
            {devices.recording_backend_error}
          </p>
        )}
        <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
          <label className="text-xs font-medium text-muted">Session name
            <input value={name} onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm text-foreground" />
          </label>
          <label className="text-xs font-medium text-muted">Task
            <input value={task} onChange={(e) => setTask(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm text-foreground" />
          </label>
          <label className="text-xs font-medium text-muted">Device
            <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm text-foreground">
              {devices?.robots.map((robot) => (
                <option key={robot.id} value={robot.id}>{robot.label}</option>
              ))}
            </select>
          </label>
          <label className="text-xs font-medium text-muted">Dataset name
            <input value={datasetName} onChange={(e) => setDatasetName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm text-foreground" />
          </label>
          <label className="text-xs font-medium text-muted">FPS
            <input type="number" min={1} max={60} value={fps} onChange={(e) => setFps(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm text-foreground" />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-muted">
            {selectedRobot ? `${selectedRobot.label}: ${selectedRobot.message}` : "No robot device discovered"}
          </p>
          <div className="flex gap-2">
            <button type="button" disabled={busy || !deviceId || selectedCameras.length === 0}
              onClick={() => void create()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground disabled:opacity-50">
              <RefreshCw className="size-3.5" /> Create session
            </button>
            <button type="button" disabled={busy || !session}
              onClick={() => void validate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground disabled:opacity-50">
              <CircleCheck className="size-3.5" /> Validate
            </button>
            <button type="button" disabled={busy || !session || session.state === "recording"}
              onClick={() => void start()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:opacity-50">
              <Play className="size-3.5" /> Start recording
            </button>
          </div>
        </div>
      </section>

      <section className="flex flex-col gap-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Camera className="size-4 text-muted" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-foreground">Camera previews</h2>
          </div>
          <p className="text-xs text-muted">{selectedCameras.length} selected</p>
        </div>
        {cameras.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-border bg-surface px-4 py-8 text-center text-sm text-muted">
            No backend-discovered cameras are available.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {cameras.map((camera) => (
              <CameraCard key={`${camera.id}:${camera.present}`} camera={camera} selected={selectedCameras.includes(camera.id)} onToggle={toggleCamera} />
            ))}
          </div>
        )}
        <BrowserCameraPanel />
      </section>

      <div className="grid gap-6 xl:grid-cols-2">
        <ValidationPanel validation={validation} />
        <section className="rounded-2xl border border-border bg-surface p-5">
          <h2 className="text-sm font-semibold text-foreground">Recording sessions</h2>
          <div className="mt-4 space-y-3">
            {sessions.length === 0 ? (
              <p className="rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs text-muted">
                No recording sessions have been created.
              </p>
            ) : sessions.map((item) => (
              <SessionCard key={item.id} session={item} busy={busy} onStop={(id) => void stop(id)} />
            ))}
          </div>
        </section>
      </div>

      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex items-center gap-2.5">
          <FolderOpen className="size-4 text-muted" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">Recording history</h2>
        </div>
        {history.length === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-5 text-xs text-muted">
            No LeRobot datasets have been finalized yet.
          </p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[44rem] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted">
                  <th className="py-2 pr-4">Dataset</th><th className="py-2 pr-4">Episodes</th>
                  <th className="py-2 pr-4">Frames</th><th className="py-2 pr-4">Videos</th>
                  <th className="py-2 pr-4">FPS</th><th className="py-2 pr-4">Updated</th><th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {history.map((dataset) => (
                  <tr key={dataset.dataset_path}>
                    <td className="py-3 pr-4"><p className="font-medium text-foreground">{dataset.dataset_name}</p><p className="font-mono text-[11px] text-muted">{dataset.dataset_path}</p></td>
                    <td className="py-3 pr-4">{dataset.total_episodes}</td>
                    <td className="py-3 pr-4">{dataset.total_frames}</td>
                    <td className="py-3 pr-4">{dataset.total_videos}</td>
                    <td className="py-3 pr-4">{dataset.fps ?? "—"}</td>
                    <td className="py-3 pr-4">{fmtTime(dataset.last_recorded_at)}</td>
                    <td className="py-3"><span className={`rounded-full border px-2 py-0.5 text-[11px] ${statusClass(dataset.status)}`}>{dataset.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
