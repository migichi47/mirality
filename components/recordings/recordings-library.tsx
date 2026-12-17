"use client";

import {
  fetchRecordingLibrary,
  fetchRecordingRoot,
  recordingLibraryVideoUrl,
  type RecordingLibraryDataset,
  type RecordingLibraryEpisode,
  type RecordingLibraryResponse,
  type RecordingRootStatus,
} from "@/lib/mirality-api";
import {
  ChevronRight,
  Clapperboard,
  Database,
  Film,
  Folder,
  FolderOpen,
  HardDrive,
  Home,
  RefreshCw,
  Video,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

function fmtBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function fmtDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function DatasetTile({ dataset, onOpen }: { dataset: RecordingLibraryDataset; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="group flex flex-col items-center gap-2 rounded-2xl border border-transparent p-4 text-center transition-colors hover:border-border hover:bg-surface-2/60"
    >
      <span className="relative">
        <Folder className="size-14 text-gold transition-transform group-hover:scale-105" aria-hidden="true" />
        <span className="absolute -right-1 -bottom-1 rounded-full border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] font-semibold text-foreground">
          {dataset.episodes.length}
        </span>
      </span>
      <span className="w-full">
        <span className="block truncate text-sm font-semibold text-foreground">{dataset.name}</span>
        <span className="mt-0.5 block text-[11px] text-muted">
          {dataset.episodes.length} episode{dataset.episodes.length === 1 ? "" : "s"} · {fmtBytes(dataset.size_bytes)}
        </span>
        <span className="mt-0.5 block font-mono text-[10px] text-muted">{fmtDate(dataset.modified_at)}</span>
      </span>
    </button>
  );
}

function EpisodeTile({ episode, onOpen, selected }: {
  episode: RecordingLibraryEpisode;
  onOpen: () => void;
  selected: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className={`group flex flex-col items-center gap-2 rounded-2xl border p-4 text-center transition-colors ${
        selected
          ? "border-primary/60 bg-primary/10"
          : "border-transparent hover:border-border hover:bg-surface-2/60"
      }`}
    >
      <span className="relative">
        <Film className={`size-14 transition-transform group-hover:scale-105 ${selected ? "text-primary" : "text-primary/70"}`} aria-hidden="true" />
        <span className="absolute -right-1 -bottom-1 rounded-full border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] font-semibold text-foreground">
          {episode.videos.length}
        </span>
      </span>
      <span className="w-full">
        <span className="block truncate text-sm font-semibold text-foreground">{episode.name}</span>
        <span className="mt-0.5 block text-[11px] text-muted">
          {episode.length != null ? `${episode.length} frames` : "no frames"} · {episode.videos.length} video{episode.videos.length === 1 ? "" : "s"}
        </span>
        {episode.tasks[0] && (
          <span className="mt-0.5 block truncate text-[10px] italic text-muted">{episode.tasks[0]}</span>
        )}
      </span>
    </button>
  );
}

export function RecordingsLibrary() {
  const [library, setLibrary] = useState<RecordingLibraryResponse | null>(null);
  const [root, setRoot] = useState<RecordingRootStatus | null>(null);
  const [datasetName, setDatasetName] = useState<string | null>(null);
  const [episodeIndex, setEpisodeIndex] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const [libraryResponse, rootResponse] = await Promise.all([
        fetchRecordingLibrary(), fetchRecordingRoot(),
      ]);
      setLibrary(libraryResponse);
      setRoot(rootResponse);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "recordings library unavailable");
    }
  };

  useEffect(() => {
    const initial = setTimeout(() => void load(), 0);
    const timer = setInterval(() => void load(), 8000);
    return () => { clearTimeout(initial); clearInterval(timer); };
  }, []);

  const dataset = useMemo(
    () => library?.datasets.find((item) => item.name === datasetName) ?? null,
    [library, datasetName],
  );
  const episode = useMemo(
    () => dataset?.episodes.find((item) => item.index === episodeIndex) ?? null,
    [dataset, episodeIndex],
  );

  const openDataset = (name: string) => {
    setDatasetName(name);
    setEpisodeIndex(null);
  };

  return (
    <div className="flex flex-col gap-6">
      {error && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-500">
          {error}
        </p>
      )}

      <section className="rounded-2xl border border-border bg-surface px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <nav className="flex min-w-0 items-center gap-1 text-sm" aria-label="Recordings location">
            <button
              type="button"
              onClick={() => { setDatasetName(null); setEpisodeIndex(null); }}
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 font-semibold text-foreground hover:bg-surface-2"
            >
              <Home className="size-4 text-muted" aria-hidden="true" /> Recordings
            </button>
            {dataset && (
              <>
                <ChevronRight className="size-3.5 shrink-0 text-muted" aria-hidden="true" />
                <button
                  type="button"
                  onClick={() => setEpisodeIndex(null)}
                  className="inline-flex max-w-60 items-center gap-1.5 truncate rounded-lg px-2 py-1 font-semibold text-foreground hover:bg-surface-2"
                >
                  <FolderOpen className="size-4 shrink-0 text-gold" aria-hidden="true" />
                  {dataset.name}
                </button>
              </>
            )}
            {episode && (
              <>
                <ChevronRight className="size-3.5 shrink-0 text-muted" aria-hidden="true" />
                <span className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 font-semibold text-foreground">
                  <Film className="size-4 text-primary" aria-hidden="true" />
                  {episode.name}
                </span>
              </>
            )}
          </nav>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs font-semibold text-foreground hover:border-primary/60"
          >
            <RefreshCw className="size-3.5" /> Refresh
          </button>
        </div>
      </section>

      {!library ? (
        <p className="rounded-2xl border border-dashed border-border bg-surface px-4 py-10 text-center text-sm text-muted">
          Scanning the recordings folder…
        </p>
      ) : !dataset ? (
        <section className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <HardDrive className="size-4 text-muted" aria-hidden="true" />
              <div>
                <h2 className="text-sm font-semibold text-foreground">This PC &gt; Mirality &gt; recordings</h2>
                <p className="mt-0.5 break-all font-mono text-[11px] text-muted">
                  {library?.root ?? root?.root ?? "checking"}
                </p>
              </div>
            </div>
            {root && (
              <p className="text-xs text-muted">{fmtBytes(root.free_bytes ?? 0)} free</p>
            )}
          </div>
          {library && library.datasets.length === 0 ? (
            <div className="mt-5 flex flex-col items-center gap-2 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-10 text-center">
              <Clapperboard className="size-8 text-muted" aria-hidden="true" />
              <p className="text-sm font-medium text-foreground">No recorded episodes yet</p>
              <p className="max-w-sm text-xs text-muted">
                Record a session on the LeRobot Record page; finished episodes appear here as folders and video files.
              </p>
            </div>
          ) : (
            <div className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
              {library?.datasets.map((item) => (
                <DatasetTile key={item.name} dataset={item} onOpen={() => openDataset(item.name)} />
              ))}
            </div>
          )}
        </section>
      ) : (
        <section className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Database className="size-4 text-muted" aria-hidden="true" />
              <div>
                <h2 className="text-sm font-semibold text-foreground">{dataset.name}</h2>
                <p className="mt-0.5 font-mono text-[11px] text-muted">
                  {dataset.episodes.length} episode{dataset.episodes.length === 1 ? "" : "s"} ·{" "}
                  {dataset.total_frames} frames{dataset.fps ? ` · ${dataset.fps} fps` : ""} ·{" "}
                  {fmtBytes(dataset.size_bytes)}
                </p>
              </div>
            </div>
            {dataset.tasks.length > 0 && (
              <p className="max-w-72 truncate text-xs italic text-muted" title={dataset.tasks.join(" · ")}>
                {dataset.tasks.join(" · ")}
              </p>
            )}
          </div>
          {dataset.episodes.length === 0 ? (
            <p className="mt-5 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-8 text-center text-sm text-muted">
              This dataset has no episodes with recorded video yet.
            </p>
          ) : (
            <div className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
              {dataset.episodes.map((item) => (
                <EpisodeTile
                  key={item.index}
                  episode={item}
                  selected={episodeIndex === item.index}
                  onOpen={() => setEpisodeIndex(episodeIndex === item.index ? null : item.index)}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {episode && dataset && (
        <section className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Clapperboard className="size-4 text-muted" aria-hidden="true" />
              <div>
                <h2 className="text-sm font-semibold text-foreground">{episode.name}</h2>
                <p className="mt-0.5 text-xs text-muted">
                  {dataset.name}
                  {episode.tasks[0] ? ` · “${episode.tasks[0]}”` : ""}
                  {episode.length != null ? ` · ${episode.length} frames` : ""}
                </p>
              </div>
            </div>
          </div>
          {episode.videos.length === 0 ? (
            <p className="mt-4 rounded-xl border border-dashed border-border bg-surface-2/60 px-4 py-6 text-center text-xs text-muted">
              This episode has telemetry but no recorded video files.
            </p>
          ) : (
            <div className={`mt-4 grid gap-4 ${episode.videos.length > 1 ? "lg:grid-cols-2" : ""}`}>
              {episode.videos.map((video) => (
                <figure key={video.key} className="overflow-hidden rounded-xl border border-border bg-surface-2/60">
                  <video
                    src={recordingLibraryVideoUrl(video.url)}
                    controls
                    preload="metadata"
                    className="aspect-video w-full bg-black object-contain"
                  />
                  <figcaption className="flex items-center justify-between gap-3 px-3 py-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground">
                      <Video className="size-3.5 text-muted" aria-hidden="true" />
                      {video.camera}
                    </span>
                    <span className="font-mono text-[10px] text-muted">{fmtBytes(video.size_bytes)}</span>
                  </figcaption>
                </figure>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
