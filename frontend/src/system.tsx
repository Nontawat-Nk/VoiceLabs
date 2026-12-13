import { useState } from "react";
import {
  Download,
  Trash2,
  Check,
  Cpu,
  HardDrive,
  RefreshCw,
  ShieldCheck,
  Save,
  Box,
  Activity,
} from "lucide-react";
import {
  api,
  State,
  Report,
  bytes,
  Title,
  Rows,
  OptionsForm,
  Empty,
  date,
  clock,
  completed,
} from "./shared";

type Props = { state: State; report: Report; refresh: () => void };
export function Models({ state, report, refresh }: Props) {
  async function manage(name: string, remove: boolean) {
    if (
      remove &&
      !confirm(
        "Delete the local " +
          name +
          " model? Existing transcripts will remain.",
      )
    )
      return;
    try {
      await api("models/" + name, remove ? "DELETE" : "POST");
      refresh();
    } catch (e) {
      report((e as Error).message);
    }
  }
  return (
    <>
      <Title
        title="AI Models"
        sub="Downloads use Hugging Face. Installed models run offline."
      />
      <div className="model-grid">
        {state.models.map((m) => (
          <div className="panel pad stack" key={m.name}>
            <div className="flex justify-between items-center">
              <h2>
                <Box />
                {m.name}
              </h2>
              {m.ready ? (
                <span className="badge completed">
                  <Check size={14} />
                  Installed
                </span>
              ) : (
                <p>{m.downloaded === null ? "Not installed" : "Downloading"}</p>
              )}
            </div>
            <p>
              {
                (
                  {
                    tiny: "Fastest for quick drafts.",
                    base: "Lightweight for short recordings.",
                    small: "A balance of speed and accuracy.",
                    medium: "More detail for complex speech.",
                    turbo:
                      "Optimized for faster transcription on capable hardware.",
                    "large-v3": "Full-size model for detailed transcription.",
                  } as Record<string, string>
                )[m.name]
              }
            </p>
            <Rows
              items={[
                ["Download size", bytes(m.size)],
                ["Local size", bytes(m.local)],
                [
                  m.compact ? "General memory estimate" : "Estimated memory",
                  bytes(m.memory * 2 ** 20),
                ],
                ...(m.compact
                  ? [
                      [
                        "Low VRAM · INT8/FP16",
                        m.compact.standard + " MiB with VAD",
                      ] as [string, string],
                    ]
                  : []),
              ]}
            />
            {m.error && <p className="warn">{m.error}</p>}
            {m.downloaded !== null ? (
              <div className="progress">
                <progress value={m.downloaded} max={m.size} />
                {Math.floor((m.downloaded * 100) / m.size)}%
              </div>
            ) : (
              <button
                className={m.ready ? "secondary danger" : "secondary"}
                onClick={() => manage(m.name, m.ready)}
              >
                {m.ready ? <Trash2 /> : <Download />}
                {m.ready ? "Delete model" : "Download"}
              </button>
            )}
          </div>
        ))}
      </div>
      <p className="path">{state.model_dir}</p>
    </>
  );
}
export function Hardware({ state, report, refresh }: Props) {
  const h = state.hardware;
  const compact = state.models.find((m) => m.name === "large-v3")?.compact;
  const [busy, set] = useState(false);
  async function detect() {
    set(true);
    try {
      await api("hardware", "POST");
      refresh();
    } catch (e) {
      report((e as Error).message);
    } finally {
      set(false);
    }
  }
  return (
    <>
      <Title
        title="Hardware diagnostics"
        sub={"CTranslate2 " + h.version + " · Device and memory snapshot"}
      >
        <button className="secondary" disabled={busy} onClick={detect}>
          <RefreshCw className={busy ? "animate-spin" : ""} />
          Refresh
        </button>
      </Title>
      <div className="stack">
        <div className="panel pad">
          <h2>
            <Activity />
            Recommended configuration
          </h2>
          <p className="mt-3">
            {h.recommended} · {h.device.toUpperCase()} · {h.compute}
          </p>
          <p className="mt-2">
            VoiceLabs checks available memory before each job and retries on CPU
            if CUDA fails.
          </p>
        </div>
        <div className="panel pad">
          <h2>
            <Cpu />
            {h.cpu}
          </h2>
          <Rows
            items={[
              ["Physical cores", h.cores],
              ["Logical processors", h.threads],
              ["System RAM", h.ram + " MiB"],
              ["Available RAM", h.available + " MiB"],
              ["Supported compute types", h.cpu_types.join(", ")],
            ]}
          />
        </div>
        <div className="panel pad">
          <h2>
            <HardDrive />
            {h.gpu || "No NVIDIA GPU detected"}
          </h2>
          <Rows
            items={[
              ["CUDA", h.cuda ? "Available" : "Unavailable"],
              ["Driver", h.driver],
              ["Total VRAM", h.vram + " MiB"],
              ["Free VRAM", h.free + " MiB"],
              ["Supported compute types", h.cuda_types.join(", ")],
            ]}
          />
          {compact && (
            <>
              <h3 className="mt-4">Large-v3 · INT8/FP16 with VAD</h3>
              <Rows
                items={[
                  [
                    "Beam 1–5",
                    compact.standard +
                      " MiB free · " +
                      (compact.free >= compact.standard
                        ? "GPU eligible"
                        : "CPU"),
                  ],
                  [
                    "Beam 6–10 or word timestamps",
                    compact.heavy +
                      " MiB free · " +
                      (compact.free >= compact.heavy ? "GPU eligible" : "CPU"),
                  ],
                ]}
              />
              <p>
                Auto can select Low VRAM mode. VoiceLabs checks free VRAM again
                when the job starts.
              </p>
            </>
          )}
          {h.reason && <p className="warn">{h.reason}</p>}
        </div>
      </div>
    </>
  );
}
export function Settings({
  state,
  report,
  refresh,
  storage,
  theme,
  setTheme,
}: Props & { storage: boolean; theme: string; setTheme: (v: string) => void }) {
  const [prefs, set] = useState(state.preferences);
  async function save() {
    try {
      await api("preferences", "PUT", prefs);
      refresh();
      report("Preferences saved.");
    } catch (e) {
      report((e as Error).message);
    }
  }
  return (
    <>
      <Title
        title={storage ? "Storage" : "General"}
        sub={
          storage
            ? "Manage local files and retention."
            : "Personalize your workspace and transcription defaults."
        }
      />
      <div className="stack">
        {!storage ? (
          <>
            <label className="appearance">
              Appearance
              <select value={theme} onChange={(e) => setTheme(e.target.value)}>
                <option value="system">System</option>
                <option value="light">Light</option>
                <option value="dark">Dark</option>
              </select>
            </label>
            <section className="panel pad">
              <h2>Transcription defaults</h2>
              <OptionsForm
                options={prefs.defaults}
                set={(defaults) => set({ ...prefs, defaults })}
                models={state.models}
              />
            </section>
          </>
        ) : (
          <section className="panel pad stack">
            <h2>Local storage</h2>
            <p className="path">
              {state.storage} · {bytes(state.usage)} used · {bytes(state.disk)}{" "}
              drive capacity
            </p>
            <p>
              Set VOICELAB_DATA in .env and restart to change folders. Existing
              files stay in their original folder.
            </p>
            <div className="fields">
              {(["log_days", "revision_days"] as const).map((k) => (
                <label key={k}>
                  {k === "log_days" ? "Activity log" : "Edit revisions"} (days)
                  <input
                    type="number"
                    min="0"
                    max="3650"
                    value={prefs[k]}
                    onChange={(e) => set({ ...prefs, [k]: +e.target.value })}
                  />
                </label>
              ))}
            </div>
            <p>
              Older entries are cleared on save and startup. Use 0 to keep them
              indefinitely. Recordings and current transcripts stay until you
              confirm deletion.
            </p>
            <label className="check">
              <input
                type="checkbox"
                checked={prefs.delete_history}
                onChange={(e) =>
                  set({ ...prefs, delete_history: e.target.checked })
                }
              />
              Remove job log entries when deleting a recording
            </label>
          </section>
        )}
        <button className="primary self-end" onClick={save}>
          <Save />
          Save settings
        </button>
      </div>
    </>
  );
}
export function ActivityLog({ state }: { state: State }) {
  const done = state.jobs.filter((j) => j.has_audio !== false && completed(j));
  const elapsed = done.reduce((sum, j) => sum + j.elapsed, 0);
  const duration = done.reduce((sum, j) => sum + j.duration, 0);
  return (
    <>
      <Title
        title="Activity log"
        sub="The 100 most recent events on this computer."
      />
      <details className="mb-5">
        <summary>Processing statistics</summary>
        <Rows
          items={[
            ["Default device", state.default_device.toUpperCase()],
            [
              "Total processing time",
              clock(
                state.jobs.reduce((sum, j) => sum + j.elapsed, 0),
                true,
              ),
            ],
            [
              "Average speed for completed audio jobs",
              elapsed ? (duration / elapsed).toFixed(2) + "×" : "—",
            ],
          ]}
        />
      </details>
      <div className="panel">
        {!state.logs.length ? (
          <Empty
            icon={Activity}
            title="No activity yet"
            sub="Processing and settings events will appear here."
          />
        ) : (
          state.logs.map((l) => (
            <div key={l.id} className="record">
              <p className="mono">{date(l.created)}</p>
              <span>{l.message}</span>
            </div>
          ))
        )}
      </div>
    </>
  );
}
export function About({ state }: { state: State }) {
  return (
    <>
      <Title title="About VoiceLabs" sub="Local Audio Intelligence" />
      <div className="panel pad stack">
        <h2>
          <img src="/mark.svg" width={30} alt="" />
          VoiceLabs v{state.version}
        </h2>
        <p>
          Transcribe voice memos, review speech alongside the audio, and export
          edited transcripts or subtitles. Thai and English speech stays in its
          original language.
        </p>
        <h2>
          <ShieldCheck />
          Local processing
        </h2>
        <p>
          Recordings, models and transcripts stay on this computer. Model
          downloads require an internet connection. No API keys, cloud
          transcription or telemetry.
        </p>
        <Rows
          items={[
            ["Engine", "Faster Whisper"],
            ["Runtime", "CTranslate2 " + state.hardware.version],
            ["Audio", "PyAV · 16 kHz mono"],
            ["Database", "SQLite"],
          ]}
        />
      </div>
    </>
  );
}
