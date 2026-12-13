import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Check,
  Play,
  ScanLine,
} from "lucide-react";
import { api, clock, go, type Job, type Report } from "./shared";

export type WindowReading = {
  start: number;
  end: number;
  kind: "clear" | "pause" | "weak" | "noisy" | "weak_noisy" | "clipped";
  level: number;
  floor: number | null;
  snr: number | null;
  vad: number;
  gain: number;
  changed: boolean;
  dry?: number[];
  wet?: number[];
};
type Score = {
  logp: number;
  silence: number;
  repeated: boolean;
  uncertain: boolean;
};
export type Comparison = {
  source: Score | null;
  retry: { text: string; metrics: Score | null; prefer: boolean } | null;
};
export type Audition = (
  enhanced: boolean,
  start?: number,
  end?: number,
) => void;
const labels = {
  clear: "Clear",
  pause: "No speech",
  weak: "Weak",
  noisy: "Noisy",
  weak_noisy: "Weak + noisy",
  clipped: "Clipping",
};
const hues = {
  clear: "--success",
  pause: "--muted",
  weak: "--warning",
  noisy: "--accent",
  weak_noisy: "--noise",
  clipped: "--error",
};
const flag = (r: WindowReading) => r.kind !== "pause" && r.kind !== "clear";

export function NewComparison({
  job,
  report,
  disabled,
}: {
  job: Job;
  report: Report;
  disabled: boolean;
}) {
  const [starting, set] = useState(false);
  async function start() {
    set(true);
    try {
      await api("jobs/" + job.id + "/retry", "POST", {
        ...job.options,
        enhancement: "compare",
      });
      go("queue");
    } catch (err) {
      report((err as Error).message);
      set(false);
    }
  }
  return (
    <div className="signal-callout">
      <div>
        <strong>Audio enhancement</strong>
        <p>
          Run a separate comparison with the same model. Your edits stay here.
        </p>
      </div>
      <button
        className="secondary"
        onClick={start}
        disabled={disabled || starting}
      >
        <ScanLine />
        {starting ? "Queuing…" : "Enhance & compare"}
      </button>
    </div>
  );
}

export function Quality({
  windows,
  duration,
  time,
  seek,
  compare,
}: {
  windows: WindowReading[];
  duration: number;
  time: number;
  seek: (t: number) => void;
  compare: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const regions = useMemo(
    () => windows.filter((r, i) => flag(r) && r.kind !== windows[i - 1]?.kind),
    [windows],
  );
  const index = Math.max(
    0,
    windows.findLastIndex((w) => w.start <= time),
  );
  const r = windows[index];
  const prev = regions.findLast((w) => w.start < time - 0.05);
  const next = regions.find((w) => w.start > time + 0.05);
  const keys = useMemo(
    () => Array.from(new Set(windows.map((w) => w.kind))),
    [windows],
  );
  useEffect(() => {
    const el = canvas.current!;
    const ctx = el.getContext("2d")!;
    function draw() {
      el.width = Math.max(1, Math.round(el.clientWidth * devicePixelRatio));
      const styles = getComputedStyle(el);
      const scale = el.width / duration;
      for (const w of windows) {
        ctx.fillStyle = styles.getPropertyValue(hues[w.kind]);
        ctx.fillRect(
          Math.floor(w.start * scale),
          0,
          Math.ceil((w.end - w.start) * scale),
          el.height,
        );
      }
    }
    const resize = new ResizeObserver(draw);
    resize.observe(el);
    draw();
    const theme = new MutationObserver(draw);
    theme.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resize.disconnect();
      theme.disconnect();
    };
  }, [duration, windows]);
  const label =
    r.kind === "clipped"
      ? "Review source"
      : !compare
        ? "Analysis only"
        : !r.changed
          ? "Unchanged"
          : [
              r.kind.includes("noisy") ? "Denoise" : "",
              r.gain ? "+" + r.gain + " dB" : "",
            ]
              .filter(Boolean)
              .join(" · ");
  return (
    <section className="panel quality">
      <header>
        <h2>
          <Activity />
          Signal quality
        </h2>
        <div className="signal-nav">
          <span>
            {regions.length} flagged{" "}
            {regions.length === 1 ? "region" : "regions"}
          </span>
          <button
            className="icon"
            title="Previous flagged region"
            disabled={!prev}
            onClick={() => prev && seek(prev.start)}
          >
            <ArrowLeft />
          </button>
          <button
            className="icon"
            title="Next flagged region"
            disabled={!next}
            onClick={() => next && seek(next.start)}
          >
            <ArrowRight />
          </button>
        </div>
      </header>
      <div className="quality-body">
        <div className="signal-track">
          <canvas ref={canvas} height={16} aria-hidden />
          <input
            aria-label="Signal quality timeline"
            type="range"
            min={0}
            max={duration}
            step=".01"
            value={time}
            onChange={(e) => seek(+e.target.value)}
          />
          <i style={{ left: (time / duration) * 100 + "%" }} />
        </div>
        <div className="signal-key">
          {keys.map((k) => (
            <span key={k}>
              <i style={{ background: "var(" + hues[k] + ")" }} />
              {labels[k]}
            </span>
          ))}
        </div>
        <div className="measurements">
          <div>
            <small>{clock(r.start, true)}</small>
            <b style={{ color: "var(" + hues[r.kind] + ")" }}>
              {labels[r.kind]}
            </b>
          </div>
          <div>
            <small>RMS level</small>
            {r.level} dBFS
          </div>
          <div>
            <small>Noise floor</small>
            {r.floor === null ? "—" : r.floor + " dBFS"}
          </div>
          <div>
            <small>Est. SNR</small>
            {r.snr === null ? "—" : r.snr + " dB"}
          </div>
          <div>
            <small>Speech probability</small>
            {Math.round(r.vad * 100)}%
          </div>
          <div>
            <small>Processing</small>
            {label}
          </div>
        </div>
      </div>
    </section>
  );
}

function Evidence({ score }: { score: Score | null }) {
  if (!score) return null;
  return (
    <span
      className="evidence"
      title="Average log probability and estimated probability of no speech. These indicators cannot establish accuracy."
    >
      {score.repeated ? "Repeated · " : score.uncertain ? "Review · " : ""}Log P{" "}
      {score.logp.toFixed(2)} · No speech {Math.round(score.silence * 100)}%
    </span>
  );
}

export function Alternatives({
  comparison: c,
  source,
  text,
  start,
  end,
  audition,
  apply,
  locked,
}: {
  comparison: Comparison;
  source: string;
  text: string;
  start: number;
  end: number;
  audition: Audition;
  apply: (s: string) => void;
  locked: boolean;
}) {
  if (!c.retry) return <Evidence score={c.source} />;
  const options = [
    { label: "A · Original", value: source, score: c.source },
    { label: "B · Enhanced", value: c.retry.text, score: c.retry.metrics },
  ];
  return (
    <div className="alternatives" onClick={(e) => e.stopPropagation()}>
      <div className="alt-title">
        {!source
          ? "Possible missed speech"
          : !c.retry.text
            ? "No enhanced text"
            : source === c.retry.text
              ? "Matching transcripts"
              : c.retry.prefer
                ? "Higher model score on B · review"
                : "Compare transcripts"}
      </div>
      {options.map(({ label, value, score }, i) => (
        <div className="take" key={i}>
          <button
            className="plain"
            title={"Play " + label}
            onClick={() => audition(!!i, start, end)}
          >
            <Play />
            {label}
          </button>
          <div>
            {value || "No speech recognized"}
            <Evidence score={score} />
          </div>
          <button
            className="plain"
            disabled={locked || text === value || (!value && !!i)}
            onClick={() => apply(value)}
          >
            {text === value ? (
              <>
                <Check />
                Current
              </>
            ) : (
              "Use " + (i ? "B" : "A")
            )}
          </button>
        </div>
      ))}
    </div>
  );
}
