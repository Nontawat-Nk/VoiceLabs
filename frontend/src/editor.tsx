import { useEffect, useMemo, useRef, useState } from "react";
import {
  Play,
  Pause,
  Download,
  Copy,
  Undo2,
  Redo2,
  Search,
  RotateCcw,
  RotateCw,
  ChevronLeft,
  CheckCheck,
  LocateFixed,
  Maximize2,
  Minimize2,
  X,
  Activity,
} from "lucide-react";
import {
  api,
  date,
  clock,
  language,
  Job,
  Report,
  Empty,
  sourceLabels,
  Rows,
} from "./shared";
import {
  Alternatives,
  NewComparison,
  Quality,
  type Comparison,
  type WindowReading,
} from "./signal";

type Segment = {
  sequence: number;
  start: number;
  end: number;
  text: string;
  original: string;
  comparison: Comparison | null;
  words: { start: number; end: number; text: string }[];
};
type Detail = {
  job: Job;
  metadata: { rate: number; codec: string; channels: number; peaks: number[] };
  segments: Segment[];
  windows: WindowReading[];
};
type Change = { id: number; before: string; after: string };

export function Editor({ id, report }: { id: number; report: Report }) {
  const [data, set] = useState<Detail>();
  const [error, fail] = useState("");
  useEffect(() => {
    api<Detail>("jobs/" + id)
      .then(set)
      .catch((e) => fail(e.message));
  }, [id]);
  if (!data)
    return error ? (
      <p role="alert">{error}</p>
    ) : (
      <div role="status" className="skeleton">
        Loading transcript…
      </div>
    );
  return <Transcript data={data} report={report} />;
}

function Transcript({ data, report }: { data: Detail; report: Report }) {
  const { job: j, metadata: meta } = data;
  const untimed = j.ext === ".txt";
  const [focus, concentrate] = useState(false);
  const [analysis, inspect] = useState(false);
  const exporting = useRef<HTMLDialogElement>(null);
  const [parts, setParts] = useState(data.segments);
  const [playing, play] = useState(false),
    [time, tick] = useState(0);
  const [q, search] = useState(""),
    [original, setOriginal] = useState(false);
  const [format, fmt] = useState("txt"),
    [timed, timestamps] = useState(!untimed);
  const [status, setStatus] = useState("Saved");
  const tracks = useRef<(HTMLAudioElement | null)[]>([]);
  const stopAt = useRef<number | null>(null);
  const [enhanced, selectTrack] = useState(false);
  const [filter, review] = useState("all");
  const origin = j.provenance;
  const hasAudio = j.has_audio !== false;
  const compare = j.options.enhancement === "compare";
  const windows = data.windows ?? [];
  const audio = () => tracks.current[+enhanced]!;
  const peaks = useMemo(() => {
    if (!windows[0]?.dry) return meta.peaks;
    const points = windows.flatMap((w) => (enhanced ? w.wet! : w.dry!));
    const bins = Array<number>(Math.min(points.length, 220)).fill(0);
    points.forEach((peak, i) => {
      const n = Math.floor((i * bins.length) / points.length);
      bins[n] = Math.max(bins[n], peak);
    });
    return bins;
  }, [enhanced, windows, meta.peaks]);
  function audition(b: boolean, start?: number, end?: number) {
    const old = audio(),
      next = tracks.current[+b]!;
    const resume = !old.paused || start !== undefined;
    const target = start ?? old.currentTime;
    old.pause();
    next.currentTime = target;
    next.playbackRate = old.playbackRate;
    selectTrack(b);
    tick(target);
    stopAt.current = end ?? null;
    if (resume)
      void next.play().catch(() => report("Unable to play this audio."));
  }
  const undo = useRef<Change[]>([]),
    redo = useRef<Change[]>([]);
  const version = useRef(j.version),
    changes = useRef<Record<number, string>>({});
  const saving = useRef(false),
    timer = useRef(0);
  const uri = "jobs/" + j.id;
  async function flush() {
    if (saving.current || !Object.keys(changes.current).length) return;
    saving.current = true;
    const batch = changes.current;
    changes.current = {};
    let ok = false;
    try {
      const res = await api<{ version: number }>(uri, "PUT", {
        version: version.current,
        changes: batch,
      });
      version.current = res.version;
      setStatus("Saved");
      ok = true;
    } catch (err) {
      changes.current = { ...batch, ...changes.current };
      setStatus("Save failed");
      report((err as Error).message);
    } finally {
      saving.current = false;
      if (ok && Object.keys(changes.current).length) {
        setStatus("Saving…");
        void flush();
      }
    }
  }
  useEffect(() => {
    function guard(e: BeforeUnloadEvent) {
      if (saving.current || Object.keys(changes.current).length) {
        e.preventDefault();
        e.returnValue = true;
      }
    }
    window.addEventListener("beforeunload", guard);
    return () => {
      window.removeEventListener("beforeunload", guard);
      clearTimeout(timer.current);
      void flush();
    };
  }, []);
  function change(id: number, text: string, remember = true) {
    if (remember) {
      undo.current.push({ id, before: parts[id].text, after: text });
      if (undo.current.length > 500) undo.current.shift();
      redo.current = [];
    }
    setParts((current) =>
      current.map((p, i) => (i === id ? { ...p, text } : p)),
    );
    changes.current[id] = text;
    setStatus("Saving…");
    clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, 450);
  }
  function history(back: boolean) {
    const item = (back ? undo : redo).current.pop();
    if (!item) return;
    (back ? redo : undo).current.push(item);
    change(item.id, back ? item.before : item.after, false);
  }
  function seek(t: number) {
    stopAt.current = null;
    audio().currentTime = Math.min(j.duration, Math.max(0, t));
    tick(audio().currentTime);
  }
  function text(s: Segment) {
    return original ? s.original : s.text;
  }
  const subs = ["srt", "vtt"].includes(format);
  const reviewing = analysis && !focus;
  const visible = parts.filter((p) => {
    const c = p.comparison;
    if (reviewing && filter === "retry" && !c?.retry) return false;
    if (
      reviewing &&
      filter === "changed" &&
      (!c?.retry || c.retry.text === p.original)
    )
      return false;
    if (
      reviewing &&
      filter === "review" &&
      !(c && (!c.source || c.source.uncertain || c.retry?.metrics?.uncertain))
    )
      return false;
    return (
      !q ||
      [text(p), reviewing ? c?.retry?.text : undefined].some((t) =>
        t?.toLowerCase().includes(q.toLowerCase()),
      )
    );
  });
  const current = parts.findLastIndex((p) => p.start <= time);
  function locate() {
    search("");
    review("all");
    requestAnimationFrame(() =>
      document
        .getElementById("part-" + Math.max(0, current))
        ?.scrollIntoView({ block: "center" }),
    );
  }
  return (
    <article className={"document stack " + (focus ? "focused" : "")}>
      <div className="toolbar doc-head">
        <a href="#editor">
          <ChevronLeft size={16} />
          All transcripts
        </a>
        <div className="grow" />
        <span role="status" className="plain" title="Autosave enabled">
          {status === "Save failed" ? (
            <button className="warn" onClick={flush}>
              Retry save
            </button>
          ) : (
            <>
              <CheckCheck />
              {status}
            </>
          )}
        </span>
        <button
          className="icon"
          title={focus ? "Exit Focus Mode" : "Focus Mode"}
          aria-label="Focus Mode"
          aria-pressed={focus}
          onClick={() => {
            concentrate(!focus);
            window.scrollTo(0, 0);
          }}
        >
          {focus ? <Minimize2 /> : <Maximize2 />}
        </button>
        <button
          className="primary"
          onClick={() => exporting.current?.showModal()}
        >
          <Download />
          Export
        </button>
      </div>
      <div>
        <h1>{j.name.replace(/\.[^.]+$/, "") || j.name}</h1>
        <p className="mt-2">
          {date(j.created)} · {language(j.language)} ·{" "}
          {untimed ? "Untimed text" : clock(j.duration)}
        </p>
      </div>
      {origin && !focus && (
        <details className="origin">
          <summary>
            {sourceLabels[origin.source]}
            {!hasAudio ? " · Text only" : ""}
          </summary>
          <Rows
            items={[
              ["Video", origin.title],
              ["Channel", origin.channel],
              ["Source URL", origin.source_url],
              [
                "Original language",
                origin.original_language
                  ? language(origin.original_language)
                  : "Unknown",
              ],
              ["Transcript language", language(j.language)],
              [
                "Processing mode",
                {
                  smart: "Smart Auto",
                  captions: "Caption Retrieval",
                  local: "Local Transcription",
                }[origin.method],
              ],
              [
                "Machine translation",
                origin.translated
                  ? "Yes · from " + language(origin.from_language || "")
                  : "No",
              ],
              ["Retrieved", date(origin.retrieved)],
              ["Processing time", origin.elapsed.toFixed(2) + " s"],
              ["Model", origin.model || "None"],
            ]}
          />
        </details>
      )}
      {hasAudio && (
        <section className="panel pad player">
          {(compare ? [false, true] : [false]).map((b) => (
            <audio
              key={+b}
              preload="metadata"
              ref={(el) => {
                tracks.current[+b] = el;
              }}
              src={"/api/" + uri + "/audio" + (b ? "?enhanced=true" : "")}
              onTimeUpdate={(e) => {
                if (b !== enhanced) return;
                const track = e.currentTarget;
                if (
                  stopAt.current !== null &&
                  track.currentTime >= stopAt.current
                ) {
                  track.pause();
                  stopAt.current = null;
                }
                tick(track.currentTime);
              }}
              onPlay={() => play(true)}
              onPause={() => {
                if (b === enhanced) play(false);
              }}
              onError={() => report("Could not play this audio file.")}
            />
          ))}
          <div className="wave">
            {peaks.map((value, i) => (
              <i
                key={i}
                className={
                  i / peaks.length <= time / j.duration ? "played" : ""
                }
                style={{ height: Math.max(5, Math.sqrt(value) * 100) + "%" }}
              />
            ))}
            <input
              type="range"
              aria-label="Seek"
              min={0}
              max={j.duration}
              step=".01"
              value={time}
              onChange={(e) => seek(+e.target.value)}
            />
            <span style={{ left: (time / j.duration) * 100 + "%" }} />
          </div>
          <div className="toolbar">
            <button
              className="icon"
              title="Back 5 seconds"
              aria-label="Back 5 seconds"
              onClick={() => seek(time - 5)}
            >
              <RotateCcw />
            </button>
            <button
              className="primary"
              aria-label={playing ? "Pause" : "Play"}
              onClick={() =>
                playing
                  ? audio().pause()
                  : audio()
                      .play()
                      .catch(() => report("Unable to play this audio."))
              }
            >
              {playing ? <Pause /> : <Play />}
            </button>
            <button
              className="icon"
              title="Forward 5 seconds"
              aria-label="Forward 5 seconds"
              onClick={() => seek(time + 5)}
            >
              <RotateCw />
            </button>
            <span className="mono grow">
              {clock(time)} / {clock(j.duration)}
            </span>
            <button
              className="icon"
              aria-label="Find current segment"
              title="Find current segment"
              onClick={locate}
            >
              <LocateFixed />
            </button>
            <select
              aria-label="Playback speed"
              defaultValue="1"
              onChange={(e) => {
                audio().playbackRate = +e.target.value;
              }}
            >
              {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((n) => (
                <option key={n} value={n}>
                  {n}×
                </option>
              ))}
            </select>
          </div>
        </section>
      )}
      {hasAudio && !focus && (
        <div className="inspection">
          <div className="toolbar">
            <button
              className="plain"
              aria-expanded={analysis}
              onClick={() => inspect(!analysis)}
            >
              <Activity />
              Audio analysis
            </button>
            {compare && (
              <div className="takes" role="group" aria-label="Playback source">
                <button
                  aria-pressed={!enhanced}
                  onClick={() => audition(false)}
                >
                  A · Original
                </button>
                <button aria-pressed={enhanced} onClick={() => audition(true)}>
                  B · Enhanced
                </button>
              </div>
            )}
          </div>
          {analysis && (
            <div className="stack mt-4">
              <p>
                {meta.codec.toUpperCase()} · {meta.rate} Hz · {meta.channels} ch
                · {j.options.model} · {j.device?.toUpperCase()} / {j.compute}
              </p>
              {!!windows.length && (
                <Quality
                  windows={windows}
                  duration={j.duration}
                  time={time}
                  seek={seek}
                  compare={compare}
                />
              )}
              {!compare && (
                <NewComparison
                  job={j}
                  report={report}
                  disabled={status !== "Saved"}
                />
              )}
              {!!windows.length && (
                <p>
                  Review scores and available alternatives below each paragraph.
                </p>
              )}
            </div>
          )}
        </div>
      )}
      <dialog aria-label="Export options" ref={exporting}>
        <div className="stack pad">
          <button
            className="icon self-end"
            aria-label="Close"
            onClick={() => exporting.current?.close()}
          >
            <X />
          </button>
          <h2 className="grow">
            Export {original ? "original" : "transcript"}
          </h2>
          <select
            aria-label="Export format"
            value={format}
            onChange={(e) => fmt(e.target.value)}
          >
            {["txt", "md", "json", "srt", "vtt", "csv"]
              .filter((f) => !untimed || !["srt", "vtt"].includes(f))
              .map((f) => (
                <option key={f} value={f}>
                  {f.toUpperCase()}
                </option>
              ))}
          </select>
          <label className="check">
            <input
              type="checkbox"
              disabled={subs || untimed}
              checked={timed || subs}
              onChange={(e) => timestamps(e.target.checked)}
            />
            Timestamps
          </label>
          <button
            className="primary"
            disabled={status !== "Saved"}
            onClick={() => {
              exporting.current?.close();
              location.href =
                "/api/" +
                uri +
                "/export/" +
                format +
                "?timestamps=" +
                (timed || subs) +
                "&original=" +
                original;
            }}
          >
            <Download />
            Export
          </button>
        </div>
      </dialog>
      <section className="paper">
        <div className="toolbar tools">
          <div className="tabs">
            <button aria-pressed={!original} onClick={() => setOriginal(false)}>
              Transcript
            </button>
            <button aria-pressed={original} onClick={() => setOriginal(true)}>
              Original
            </button>
          </div>
          <div className="search">
            <Search />
            <input
              aria-label="Search transcript"
              placeholder="Search transcript"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
          </div>
          <button
            className="icon"
            title="Undo"
            disabled={original || !undo.current.length}
            onClick={() => history(true)}
          >
            <Undo2 />
          </button>
          <button
            className="icon"
            title="Redo"
            disabled={original || !redo.current.length}
            onClick={() => history(false)}
          >
            <Redo2 />
          </button>
          <button
            className="secondary"
            onClick={() =>
              navigator.clipboard
                .writeText(
                  parts
                    .map(text)
                    .filter((t) => t.trim())
                    .join("\n"),
                )
                .then(() => report("Transcript copied."))
                .catch(() => report("Clipboard access denied."))
            }
          >
            <Copy />
            Copy
          </button>
        </div>
        {reviewing && (
          <div className="review">
            {" "}
            {!!windows.length && (
              <select
                aria-label="Review segments"
                value={filter}
                onChange={(e) => review(e.target.value)}
              >
                <option value="all">All segments</option>
                {compare && <option value="retry">Retried segments</option>}
                {compare && <option value="changed">Different results</option>}
                <option value="review">Needs review</option>
              </select>
            )}
          </div>
        )}
        {!visible.length && (
          <Empty
            title={
              q || (reviewing && filter !== "all")
                ? "No matches"
                : "No speech detected"
            }
            sub={
              q || (reviewing && filter !== "all")
                ? "Try a different filter or search."
                : "Run again with different voice detection settings."
            }
          />
        )}
        {visible.map((s) => (
          <div
            id={"part-" + s.sequence}
            className={
              "segment " +
              (hasAudio && time >= s.start && time < s.end ? "current" : "")
            }
            key={s.sequence}
          >
            <button
              className="mono"
              disabled={!hasAudio}
              title={
                untimed
                  ? "Line number"
                  : hasAudio
                    ? "Seek to segment"
                    : "Timestamp · no local audio"
              }
              onClick={() => seek(s.start)}
            >
              {untimed ? "#" + (s.sequence + 1) : clock(s.start)}
            </button>
            <div>
              <textarea
                lang={/[ก-๛]/.test(text(s)) ? "th" : "en"}
                aria-label={"Segment " + (s.sequence + 1)}
                rows={1}
                value={text(s)}
                placeholder={s.original ? "" : "No speech recognized"}
                readOnly={original}
                onBlur={() => void flush()}
                onChange={(e) => change(s.sequence, e.target.value)}
                onKeyDown={(e) => {
                  if (
                    !original &&
                    (e.ctrlKey || e.metaKey) &&
                    ["z", "y"].includes(e.key.toLowerCase())
                  ) {
                    e.preventDefault();
                    history(e.key.toLowerCase() === "z" && !e.shiftKey);
                  }
                }}
              />
              {reviewing && s.comparison && (
                <Alternatives
                  comparison={s.comparison}
                  source={s.original}
                  text={text(s)}
                  start={s.start}
                  end={s.end}
                  audition={audition}
                  locked={original}
                  apply={(value) => change(s.sequence, value)}
                />
              )}
              {reviewing && s.words.length > 0 && (
                <details onClick={(e) => e.stopPropagation()}>
                  <summary>Original word timestamps</summary>
                  {s.words.map((w, i) => (
                    <button
                      className="word"
                      key={i}
                      onClick={() => seek(w.start)}
                    >
                      {w.text} <small>{w.start.toFixed(2)}s</small>
                    </button>
                  ))}
                </details>
              )}
            </div>
          </div>
        ))}
      </section>
    </article>
  );
}
