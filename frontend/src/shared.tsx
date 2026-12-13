import type { Provider, Diagnostic } from "./provider";
import { useRef, useState } from "react";
import {
  Upload,
  Link2,
  FolderOpen,
  LockKeyhole,
  AudioLines,
  Check,
  LoaderCircle,
  CircleAlert,
  Clock3,
  Ban,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export type Options = {
  model: string;
  language: string;
  device: string;
  enhancement?: "off" | "analyze" | "compare";
  vad: boolean;
  words: boolean;
  beam: number;
  silence: number;
  threshold: number;
  prompt: string;
  hints: string;
};
export type Prefs = {
  defaults: Options;
  log_days: number;
  revision_days: number;
  delete_history: boolean;
};
export const sourceLabels = {
  manual: "YouTube Manual Captions",
  automatic: "YouTube Automatic Captions",
  translated: "YouTube Translated Captions",
  whisper: "Local Whisper Transcription",
};
export type Provenance = {
  source: keyof typeof sourceLabels;
  source_url: string;
  video_id: string;
  title: string;
  channel: string | null;
  original_language: string | null;
  language: string | null;
  method: "smart" | "captions" | "local";
  retrieved: number;
  elapsed: number;
  model: string | null;
  translated: boolean;
  from_language?: string;
};
export type Job = {
  provenance: Provenance | null;
  has_audio: boolean;
  ext: string;
  id: number;
  recording: string;
  name: string;
  created: number;
  imported: number;
  duration: number;
  elapsed: number;
  size: number;
  position: number;
  options: Options;
  device: string;
  compute: string;
  status: string;
  language: string;
  error: string;
  note: string;
  version: number;
};
export type Model = {
  name: string;
  ready: boolean;
  local: number;
  size: number;
  memory: number;
  compact?: { free: number; standard: number; heavy: number };
  downloaded: number | null;
  error: string;
};
export type LinkItem = {
  diagnostic?: Diagnostic;
  id: number;
  line: number;
  provider: string;
  mode?: "smart" | "captions" | "local" | null;
  video: string | null;
  status:
    "waiting" | "downloading" | "invalid" | "duplicate" | "failed" | "skipped";
  error: string;
};
export const pendingDownload = (item: LinkItem) =>
  item.status === "waiting" || item.status === "downloading";
export type State = {
  jobs: Job[];
  downloads: LinkItem[];
  youtube_provider?: Provider;
  youtube: { phase: string; received: number; total: number | null } | null;
  preferences: Prefs;
  default_device: string;
  models: Model[];
  logs: { id: number; created: number; message: string }[];
  storage: string;
  model_dir: string;
  usage: number;
  version: string;
  disk: number;
  hardware: {
    cpu: string;
    cores: number;
    threads: number;
    ram: number;
    available: number;
    gpu: string;
    vram: number;
    free: number;
    driver: string;
    cuda: boolean;
    cpu_types: string[];
    cuda_types: string[];
    reason: string;
    version: string;
    recommended: string;
    device: string;
    compute: string;
  };
};
export type Report = (message: string) => void;
export const go = (page: string) => {
  location.hash = page;
};
export const pending = (j: Job) => ["processing", "queued"].includes(j.status);
export const completed = (j: Job) => j.status === "completed";
export const unique = (jobs: Job[]) =>
  Array.from(new Set(jobs.map((j) => j.recording))).map((id) =>
    jobs.find((j) => j.recording === id)!,
  );
export const language = (key: string) =>
  ({
    und: "Unspecified",
    en: "English",
    th: "Thai",
    mixed: "Thai + English",
    auto: "Auto",
  })[key] ||
  key ||
  "—";
export const bytes = (n: number) =>
  n >= 2 ** 30
    ? (n / 2 ** 30).toFixed(2) + " GB"
    : n >= 2 ** 20
      ? (n / 2 ** 20).toFixed(1) + " MB"
      : Math.ceil(n / 1024) + " KB";
export const date = (t: number) =>
  new Date(t * 1000).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
export function clock(t: number, full = false) {
  const n = Math.floor(t || 0),
    pad = (v: number) => String(v).padStart(2, "0");
  return (
    (full || n >= 3600 ? pad(Math.floor(n / 3600)) + ":" : "") +
    pad(Math.floor(n / 60) % 60) +
    ":" +
    pad(n % 60)
  );
}
export async function api<T = unknown>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const data = body instanceof FormData;
  const res = await fetch("/api/" + path, {
    method,
    headers: {
      "X-VoiceLab": "1",
      ...(!data && body ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    if (res.status === 405 && path.startsWith("import/youtube")) {
      throw new Error(
        "The local server does not support this YouTube action. Once the queue is idle, run stop.ps1, then start.ps1 and refresh this page.",
      );
    }
    const error = await res.json().catch(() => null);
    throw Object.assign(
      new Error(
        typeof error?.detail === "string"
          ? error.detail
          : error?.detail?.[0]?.msg || "Request failed (" + res.status + ")",
      ),
      { diagnostic: error?.diagnostic },
    );
  }
  return res.json();
}
export function Title({
  title,
  sub,
  children,
}: {
  title: string;
  sub: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="title">
      <div className="min-w-0">
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
      {children}
    </div>
  );
}
export function Empty({
  icon: Icon = AudioLines,
  title,
  sub,
}: {
  icon?: LucideIcon;
  title: string;
  sub: string;
}) {
  return (
    <div className="empty">
      <span>
        <Icon size={26} />
      </span>
      <h3>{title}</h3>
      <p>{sub}</p>
    </div>
  );
}
export function Badge({ status }: { status: string }) {
  const Icon =
    {
      completed: Check,
      failed: CircleAlert,
      queued: Clock3,
      processing: LoaderCircle,
      cancelled: Ban,
    }[status] || Check;
  return (
    <span className={"badge " + status}>
      <Icon
        size={13}
        className={status === "processing" ? "animate-spin" : ""}
      />
      {status}
    </span>
  );
}
export function Rows({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl>
      {items.map(([title, value]) => (
        <div key={title}>
          <dt>{title}</dt>
          <dd>{value || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
const formats = [
  "M4A",
  "MP3",
  "WAV",
  "AAC",
  "FLAC",
  "OGG",
  "MP4",
  "MOV",
  "WebM",
];
// Decorative contours only. The document player uses the recording's peaks.
function Ribbon({ right = false }: { right?: boolean }) {
  return (
    <svg
      className={"ribbon " + (right ? "right" : "")}
      viewBox="0 0 360 200"
      preserveAspectRatio="none"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
    >
      {Array.from({ length: 32 }, (_, i) => {
        const t = i / 31;
        return (
          <path
            key={i}
            d={`M-10 ${54 + t * 84} C65 ${-50 + 210 * t} 108 ${254 - 96 * t} 192 ${106 - 46 * t} S278 ${90 + 70 * t} 370 ${90 + t * 20}`}
          />
        );
      })}
    </svg>
  );
}
export function Drop({
  add,
  home = false,
}: {
  add: (files: File[]) => void;
  home?: boolean;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [over, set] = useState(false);
  return (
    <>
      <input
        type="file"
        multiple
        hidden
        ref={picker}
        accept={formats.map((x) => "." + x.toLowerCase()).join(",")}
        onChange={(e) => {
          if (e.target.files?.length) add(Array.from(e.target.files));
          e.target.value = "";
        }}
      />
      <div
        className={"drop " + (over ? "over" : "")}
        onClick={() => picker.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          set(true);
        }}
        onDragLeave={() => set(false)}
        onDrop={(e) => {
          e.preventDefault();
          set(false);
          if (e.dataTransfer.files.length)
            add(Array.from(e.dataTransfer.files));
        }}
      >
        <Ribbon />
        <Ribbon right />
        <span className="upload">
          <Upload size={26} />
        </span>
        <strong>
          {over ? "Release to import" : "Drop your recording here"}
        </strong>
        <span title={formats.join(", ")}>M4A, MP3, WAV and more</span>
        <div className="toolbar">
          <button
            className="primary"
            onClick={(e) => {
              e.stopPropagation();
              picker.current?.click();
            }}
          >
            <FolderOpen />
            Browse Files
          </button>
          {home && (
            <a
              className="secondary"
              href="#new/links"
              onClick={(e) => e.stopPropagation()}
            >
              <Link2 />
              Paste link
            </a>
          )}
        </div>
      </div>
      {home && (
        <p className="local">
          <LockKeyhole size={14} />
          Processed locally. Never uploaded.
        </p>
      )}
    </>
  );
}
export function OptionsForm({
  options: o,
  set,
  models,
}: {
  options: Options;
  set: (o: Options) => void;
  models: Model[];
}) {
  const compact = models.find((m) => m.name === o.model)?.compact;
  const minimum =
    compact && (o.words || o.beam > 5 ? compact.heavy : compact.standard);
  const update = (item: Partial<Options>) => set({ ...o, ...item });
  return (
    <div className="options">
      <div className="fields">
        <label>
          Whisper model
          <select
            value={o.model}
            onChange={(e) => update({ model: e.target.value })}
          >
            {models.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name}
                {m.ready ? "" : " · Download required"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Language
          <select
            value={o.language}
            onChange={(e) => update({ language: e.target.value })}
          >
            <option value="auto">Detect automatically</option>
            <option value="th">Thai</option>
            <option value="en">English</option>
            <option value="mixed">Thai + English (mixed)</option>
          </select>
        </label>
      </div>
      {!models.find((m) => m.name === o.model)?.ready && (
        <p className="warn">
          This model is missing. <a href="#models">Open AI Models</a>
        </p>
      )}
      <div className="signal-option">
        <label>
          Audio enhancement
          <select
            value={o.enhancement ?? "off"}
            onChange={(e) =>
              update({ enhancement: e.target.value as Options["enhancement"] })
            }
          >
            <option value="off">Off · original audio</option>
            <option value="analyze">Analyze only</option>
            <option value="compare">Enhance &amp; compare</option>
          </select>
        </label>
        <p>
          {o.enhancement === "compare"
            ? "Adjust weak or noisy speech and retry affected segments. Compare both versions before accepting edits. Adds about 115 MB per audio hour."
            : o.enhancement === "analyze"
              ? "Map quiet speech, noise and clipping without changing the audio."
              : "Choose a signal check or compare an enhanced copy. Your source stays unchanged."}
        </p>
      </div>
      <details>
        <summary>Advanced Options</summary>{" "}
        <label>
          Device
          <select
            value={o.device}
            onChange={(e) => update({ device: e.target.value })}
          >
            <option value="auto">Auto select</option>
            <option value="cuda">Prefer NVIDIA GPU</option>
            <option value="cuda_low">NVIDIA GPU · Low VRAM</option>
            <option value="cpu">CPU only</option>
          </select>
        </label>
        {compact && minimum && o.device !== "cpu" ? (
          <p role="status">
            {o.vad ? (
              <>
                Large-v3 INT8/FP16 · {compact.free} MiB free at last hardware
                check · {minimum} MiB required.{" "}
                {compact.free >= minimum
                  ? "GPU eligible"
                  : "CPU expected at this level"}
                . Free VRAM is checked again at job start.
              </>
            ) : (
              "Enable voice activity detection (VAD) to use Large-v3 with less GPU memory."
            )}
          </p>
        ) : (
          o.device === "cuda_low" && (
            <p>
              Uses INT8 and processes one window at a time. Falls back to CPU if
              GPU memory or support is insufficient.
            </p>
          )
        )}
        <div className="fields">
          <label>
            Beam size
            <input
              type="number"
              min="1"
              max="10"
              value={o.beam}
              onChange={(e) => update({ beam: +e.target.value })}
            />
          </label>
          <label>
            Minimum silence (ms)
            <input
              type="number"
              min="100"
              max="5000"
              disabled={!o.vad}
              value={o.silence}
              onChange={(e) => update({ silence: +e.target.value })}
            />
          </label>
          <div>
            <label className="check">
              <input
                type="checkbox"
                checked={o.vad}
                onChange={(e) => update({ vad: e.target.checked })}
              />
              Voice activity detection
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={o.words}
                onChange={(e) => update({ words: e.target.checked })}
              />
              Word timestamps
            </label>
          </div>
        </div>
        <label>
          Speech threshold · lower for quiet voices
          <input
            type="number"
            min=".16"
            max=".95"
            step=".01"
            disabled={!o.vad}
            value={o.threshold ?? 0.35}
            onChange={(e) => update({ threshold: +e.target.value })}
          />
        </label>
        <label>
          Initial prompt
          <input
            placeholder="Optional context in the spoken language"
            maxLength={1000}
            value={o.prompt}
            onChange={(e) => update({ prompt: e.target.value })}
          />
        </label>
        <label>
          Vocabulary hints
          <input
            placeholder="Names or terms to recognize"
            maxLength={500}
            value={o.hints}
            onChange={(e) => update({ hints: e.target.value })}
          />
        </label>
      </details>
    </div>
  );
}
