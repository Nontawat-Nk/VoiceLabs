import { Diagnostics, Diagnostic, TranscriptFile } from "./provider";
import { useEffect, useRef, useState } from "react";
import { useLinkReview } from "./links";
import {
  Captions,
  Download,
  LoaderCircle,
  Search,
  ListPlus,
} from "lucide-react";
import {
  api,
  bytes,
  clock,
  go,
  language,
  Options,
  OptionsForm,
  sourceLabels,
  State,
  Report,
} from "./shared";

type Track = {
  id: string;
  source: "automatic" | "manual" | "translated";
  language: string;
  from_language: string | null;
  translated: boolean;
};
type Video = {
  title: string;
  channel: string | null;
  duration: number | null;
  original_language?: string | null;
  tracks?: Track[];
  recommended?: string | null;
  format?: string;
  size?: number | null;
};
const modes = [
  [
    "smart",
    "Smart Auto",
    "Prefer original manual captions, then automatic captions.",
  ],
  [
    "captions",
    "Caption Retrieval",
    "Choose a caption track. No audio or model required.",
  ],
  [
    "local",
    "Local Transcription",
    "Download audio and transcribe with Faster Whisper.",
  ],
] as const;
type Mode = (typeof modes)[number][0];

function trackName(track: Track) {
  return [
    language(track.language),
    sourceLabels[track.source],
    track.translated &&
      track.from_language &&
      "from " + language(track.from_language),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function YouTubeImport({
  report,
  state,
  options,
  set,
  refresh,
  processing,
  busy,
}: {
  report: Report;
  state: State;
  options: Options;
  set: (v: Options) => void;
  refresh: () => void;
  processing: string;
  busy: (message: string) => void;
}) {
  const [url, edit] = useState("");
  const lines = url.split(/\r?\n/);
  const batch = lines.filter((line) => line.trim()).length > 1;
  const review = useLinkReview(batch ? url : "");
  const ready = review.items.filter(
    (item) => item.video && item.status === "waiting",
  );
  const excluded = review.items.filter(
    (item) => !item.video || item.status !== "waiting",
  );
  const [allowAudio, authorize] = useState(false);
  const [captionLanguage, pickLanguage] = useState("original");
  const [mode, choose] = useState<Mode>("smart");
  const [preview, show] = useState<Video>();
  const [selected, select] = useState("");
  const [error, setError] = useState("");
  const [diagnostic, setDiagnostic] = useState<Diagnostic>();
  const provider = state.youtube_provider;
  const blocked = !!provider?.remaining;
  function fail(e: unknown) {
    setError(e instanceof Error ? e.message : String(e));
    setDiagnostic((e as { diagnostic?: Diagnostic })?.diagnostic);
    if (e) refresh();
  }
  const [permitted, confirm] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (!processing || !preview) return;
    // The idle state poll can be several seconds away when an import starts.
    const timer = window.setTimeout(refresh, 350);
    return () => window.clearTimeout(timer);
  }, [processing, preview]);
  const local = mode === "local";
  const needsAudio = local || (mode === "smart" && allowAudio);
  const modelReady = state.models.some(
    (m) => m.name === options.model && m.ready,
  );
  const canQueue =
    ready.length > 0 &&
    (local || permitted) &&
    (!needsAudio || (allowAudio && modelReady));
  const track = mode === "smart" ? preview?.recommended : selected;
  const tracks = preview?.tracks ?? [];
  const recommended = tracks.find((t) => t.id === preview?.recommended);
  const transfer = state.youtube;
  const canImport = local ? modelReady : !!track;
  function reset() {
    fail("");
    confirm(false);
    authorize(false);
    select("");
    show(undefined);
  }
  function changeMode(next: Mode) {
    if (local !== (next === "local")) reset();
    fail("");
    confirm(false);
    authorize(false);
    choose(next);
  }
  async function check() {
    reset();
    busy(local ? "Checking audio" : "Checking caption tracks");
    try {
      const result = await api<Video>(
        "import/youtube/" + (local ? "preview" : "discover"),
        "POST",
        { url: url.trim() },
      );
      show(result);
    } catch (e) {
      fail(e);
    } finally {
      busy("");
    }
  }
  async function enqueue() {
    if (!canQueue) return;
    fail("");
    busy("Adding videos to queue");
    try {
      const { added } = await api<{ added: number }>(
        "import/youtube/batch",
        "POST",
        {
          links: lines,
          options: {
            mode,
            caption_language:
              mode === "captions" ? captionLanguage : "original",
            captions_permitted: !local && permitted,
            audio_permitted: needsAudio && allowAudio,
            transcription: needsAudio ? options : undefined,
          },
        },
      );
      refresh();
      report(
        added +
          " " +
          (added === 1 ? "video" : "videos") +
          " added to the queue." +
          (added < ready.length ? " Other videos were already queued." : ""),
      );
      if (alive.current) go("queue");
    } catch (e) {
      fail(e);
    } finally {
      busy("");
    }
  }
  async function start() {
    if (!permitted || !canImport) return;
    fail("");
    busy(local ? "Preparing audio" : "Checking caption tracks");
    refresh();
    try {
      const result = await api<{ id: number }>(
        "import/youtube" + (local ? "" : "/captions"),
        "POST",
        {
          url: url.trim(),
          permitted,
          ...(local ? { options } : { mode, track }),
        },
      );
      refresh();
      if (alive.current) go(local ? "queue" : "editor/" + result.id);
    } catch (e) {
      fail(e);
    } finally {
      busy("");
    }
  }
  return (
    <div className="stack video-import">
      <Diagnostics
        provider={provider}
        error={
          blocked
            ? provider?.diagnostic
            : (diagnostic ??
              (provider?.diagnostic?.kind === "rate_limited"
                ? provider.diagnostic
                : null))
        }
      />
      <TranscriptFile busy={busy} refresh={refresh} />
      <label>
        YouTube URLs
        <textarea
          className="video-links"
          rows={batch ? Math.min(6, lines.length + 1) : 2}
          aria-describedby="video-help"
          autoComplete="off"
          spellCheck={false}
          placeholder="Paste one or more video links, one per line"
          value={url}
          onChange={(e) => {
            edit(e.target.value);
            reset();
          }}
        />
      </label>
      <div className="video-help">
        <p id="video-help">
          One finished video per line. Videos must play without sign-in.
        </p>
        {batch && (
          <button
            className="plain"
            onClick={() => {
              edit("");
              reset();
            }}
          >
            Clear all
          </button>
        )}
      </div>
      {batch && (
        <div aria-live="polite">
          {review.error ? (
            <p role="alert" className="warn">
              {review.error}
            </p>
          ) : review.items.length === 0 ? (
            <p>Checking links…</p>
          ) : (
            <>
              <strong>
                {ready.length} {ready.length === 1 ? "video" : "videos"}{" "}
                selected
              </strong>
              {excluded.length > 0 && (
                <details className="video-skips">
                  <summary>{excluded.length} will be skipped</summary>
                  {excluded.map((item) => (
                    <p key={item.line}>
                      Line {item.line} ·{" "}
                      {item.status === "duplicate"
                        ? item.error
                        : "Enter a single YouTube video URL."}
                    </p>
                  ))}
                </details>
              )}
            </>
          )}
        </div>
      )}
      <h2>
        <b>2</b>Processing mode
      </h2>
      <div className="video-modes" role="group" aria-label="Processing mode">
        {modes.map(([key, name, description]) => (
          <button
            key={key}
            aria-pressed={mode === key}
            onClick={() => changeMode(key)}
          >
            <strong>{name}</strong>
            <span>
              {batch && key === "captions"
                ? "Choose one caption language for all videos. No audio required."
                : description}
            </span>
          </button>
        ))}
      </div>
      {!batch && (
        <div className="toolbar">
          <button
            className="secondary"
            disabled={blocked || !url.trim()}
            onClick={check}
          >
            <Search />
            Preview video
          </button>
        </div>
      )}
      {preview && (
        <section className="panel pad stack">
          <div>
            <h2>{preview.title}</h2>
            <p className="mt-2">
              {[
                preview.channel,
                preview.duration && clock(preview.duration),
                local
                  ? preview.format?.toUpperCase()
                  : "Original language: " +
                    (preview.original_language
                      ? language(preview.original_language)
                      : "unknown"),
                preview.size && bytes(preview.size),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
          {local ? (
            <OptionsForm options={options} set={set} models={state.models} />
          ) : (
            <>
              {mode === "smart" ? (
                recommended ? (
                  <div>
                    <h3>{trackName(recommended)}</h3>
                    <p>
                      Only timed text will be saved. No audio or speech
                      recognition.
                    </p>
                  </div>
                ) : (
                  <div role="status">
                    <h3>No confirmed original Thai or English captions</h3>
                    <p>
                      Audio will only be downloaded if you choose local
                      transcription and confirm permission.
                    </p>
                  </div>
                )
              ) : tracks.length ? (
                <label>
                  Caption track
                  <select
                    value={selected}
                    onChange={(e) => {
                      select(e.target.value);
                      confirm(false);
                      fail("");
                    }}
                  >
                    <option value="">Choose a language and source</option>
                    {tracks.map((t) => (
                      <option key={t.id} value={t.id}>
                        {trackName(t)}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <p role="status">
                  Captions unavailable · No supported Thai or English tracks
                  were found.
                </p>
              )}
              {(!tracks.length ||
                (mode === "smart" && !recommended) ||
                error) && (
                <div className="toolbar">
                  {mode === "smart" && tracks.length > 0 && (
                    <button
                      className="secondary"
                      onClick={() => changeMode("captions")}
                    >
                      Choose another track
                    </button>
                  )}
                  <button
                    className="secondary"
                    onClick={() => changeMode("local")}
                  >
                    Use local transcription
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      )}
      {batch && (
        <>
          {mode === "captions" && (
            <label>
              Caption language
              <select
                value={captionLanguage}
                onChange={(e) => {
                  pickLanguage(e.target.value);
                  confirm(false);
                }}
              >
                <option value="original">
                  Original language (Thai or English)
                </option>
                <option value="th">Thai</option>
                <option value="en">English</option>
              </select>
            </label>
          )}
          <h2>
            <b>3</b>Queue videos
          </h2>
          <div className="stack panel pad">
            {!local && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={permitted}
                  onChange={(e) => confirm(e.target.checked)}
                />
                I have permission to save captions for all selected videos.
              </label>
            )}
            {mode !== "captions" && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={allowAudio}
                  onChange={(e) => authorize(e.target.checked)}
                />
                {local
                  ? "I have permission to download audio from all selected videos."
                  : "If original captions are unavailable, download and transcribe audio. I have permission for all selected videos."}
              </label>
            )}
            {needsAudio && (
              <OptionsForm options={options} set={set} models={state.models} />
            )}
            {!local && (
              <p>
                Machine translations are excluded.{" "}
                {needsAudio
                  ? "Network errors won’t trigger audio downloads."
                  : "Videos without matching captions stay in Queue for review."}
              </p>
            )}
          </div>
          <div className="toolbar">
            <p className="grow">Each video gets its own transcript.</p>
            <button
              className="primary"
              disabled={blocked || !canQueue}
              onClick={enqueue}
            >
              <ListPlus />
              Add to Queue
            </button>
          </div>
        </>
      )}
      {error &&
        !["rate_limited", "cooldown"].includes(diagnostic?.kind || "") && (
          <p className="warn" role="alert">
            {error}
          </p>
        )}
      {processing && (
        <div role="status" className="stack">
          <div className="toolbar">
            <LoaderCircle className="animate-spin" />
            {preview && transfer ? transfer.phase : processing}…
          </div>
          {preview && transfer && (
            <progress
              aria-label="YouTube transfer"
              value={transfer.total ? transfer.received : undefined}
              max={transfer.total || 1}
            />
          )}
        </div>
      )}
      {preview && (local || track) && (
        <>
          <h2>
            <b>3</b>
            {local ? "Start transcription" : "Save transcript"}
          </h2>
          <label className="check">
            <input
              type="checkbox"
              checked={permitted}
              onChange={(e) => confirm(e.target.checked)}
            />
            I have permission to{" "}
            {local ? "download this audio" : "save these captions"} under
            YouTube’s terms.
          </label>
          <button
            className="primary self-end"
            disabled={blocked || !permitted || !canImport}
            onClick={start}
          >
            {local ? <Download /> : <Captions />}
            {local ? "Download and transcribe" : "Import captions"}
          </button>
        </>
      )}
    </div>
  );
}
