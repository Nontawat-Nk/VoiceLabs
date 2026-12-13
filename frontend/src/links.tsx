import { Diagnostics, Diagnostic, Provider } from "./provider";
import { useEffect, useRef, useState } from "react";
import {
  CircleCheck,
  Download,
  Link2,
  LoaderCircle,
  RotateCw,
  Search,
  X,
} from "lucide-react";
import { api, bytes, clock, LinkItem, Report, State } from "./shared";

type VideoPreview = {
  title: string;
  channel: string | null;
  duration: number | null;
  format: string;
  bitrate: number | null;
  size: number | null;
  estimated: boolean;
};

type Submission = { links: string[]; permitted: boolean; count: number };

export function useLinkReview(text: string) {
  const [review, setReview] = useState<{
    text: string;
    items: LinkItem[];
    error: string;
  }>();
  useEffect(() => {
    if (!text.trim()) return;
    let current = true;
    const timer = window.setTimeout(async () => {
      try {
        const result = await api<LinkItem[]>("import/links/check", "POST", {
          links: text.split(/\r?\n/),
        });
        if (current) setReview({ text, items: result, error: "" });
      } catch (e) {
        if (current)
          setReview({ text, items: [], error: (e as Error).message });
      }
    }, 200);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [text]);

  return review?.text === text ? review : { items: [], error: "" };
}

export function useLinks(provider: Provider | undefined, refresh: () => void) {
  const [diagnostic, setDiagnostic] = useState<Diagnostic>();
  const [text, setText] = useState("");
  const { items, error } = useLinkReview(text);
  const [permitted, setPermitted] = useState(false);
  const [previews, setPreviews] = useState<
    Record<string, VideoPreview | string>
  >({});
  const [loading, setLoading] = useState("");
  const previewRun = useRef(0);
  useEffect(
    () => () => {
      previewRun.current++;
    },
    [],
  );
  const lines = text.split(/\r?\n/);
  const ready = items.filter((item) => item.status === "waiting");
  const videos = ready.filter((item) => item.video);
  const submission: Submission | undefined =
    ready.length && (!videos.length || permitted) && !loading
      ? { links: lines, permitted, count: ready.length }
      : undefined;

  function edit(value: string) {
    if (value === text) return;
    setPermitted(false);
    setText(value);
  }

  async function previewVideos() {
    setDiagnostic(undefined);
    const run = ++previewRun.current;
    for (const item of videos) {
      if (run !== previewRun.current) return;
      const video = item.video!;
      if (typeof previews[video] === "object") continue;
      setLoading(video);
      try {
        const result = await api<VideoPreview>(
          "import/youtube/preview",
          "POST",
          { url: lines[item.line - 1].trim() },
        );
        setPreviews((prev) => ({ ...prev, [video]: result }));
      } catch (e) {
        setPreviews((prev) => ({ ...prev, [video]: (e as Error).message }));
        const detail = (e as { diagnostic?: Diagnostic }).diagnostic;
        setDiagnostic(detail);
        refresh();
        if (
          detail?.kind === "rate_limited" ||
          detail?.kind === "cooldown" ||
          detail?.retry_after
        )
          break;
      }
    }
    setLoading("");
  }
  return {
    provider,
    diagnostic,
    text,
    edit,
    items,
    error,
    permitted,
    setPermitted,
    previews,
    loading,
    previewVideos,
    lines,
    ready,
    videos,
    submission,
  };
}

export function LinkInput({ batch }: { batch: ReturnType<typeof useLinks> }) {
  const { text, edit, lines, items, error, ready, videos, previews, loading } =
    batch;
  const excluded = items.length - ready.length;
  return (
    <fieldset className="panel pad link-input" disabled={!!loading}>
      <div className="link-header">
        <h2>
          <Link2 />
          Recording links
        </h2>
        {text && (
          <button className="plain" onClick={() => edit("")}>
            Clear all
          </button>
        )}
      </div>
      <p id="link-help">
        Paste one link per line. Mix YouTube, Google Drive, OneDrive and
        SharePoint links available without sign-in. YouTube links here use local
        transcription. For captions, use the YouTube tab.
      </p>
      <textarea
        aria-label="Recording links"
        aria-describedby="link-help"
        rows={5}
        placeholder={
          "https://www.youtube.com/watch?v=…\nhttps://drive.google.com/file/d/…\nhttps://1drv.ms/…"
        }
        spellCheck={false}
        autoComplete="off"
        value={text}
        onChange={(e) => edit(e.target.value)}
      />
      {error && (
        <p role="alert" className="warn">
          {error}
        </p>
      )}
      {text.trim() && !items.length && !error && (
        <p role="status">Checking links…</p>
      )}
      {items.length > 0 && (
        <>
          <div className="link-header">
            <p role="status">
              <b>{ready.length} selected</b>
              {excluded > 0 && (
                <span className="warn"> · {excluded} will be skipped</span>
              )}
            </p>
            {videos.some(
              (item) => typeof previews[item.video!] !== "object",
            ) && (
              <button
                className="secondary"
                disabled={!!batch.provider?.remaining}
                onClick={batch.previewVideos}
              >
                {loading ? (
                  <LoaderCircle className="animate-spin" />
                ) : (
                  <Search />
                )}
                {loading
                  ? "Loading previews…"
                  : videos.length === 1
                    ? "Preview video"
                    : "Preview videos"}
              </button>
            )}
          </div>
          {videos.length > 0 &&
            (batch.diagnostic || !!batch.provider?.remaining) && (
              <Diagnostics
                provider={batch.provider}
                error={batch.diagnostic ?? batch.provider?.diagnostic}
              />
            )}
          <div className="link-list">
            {items.map((item) => {
              const preview = item.video && previews[item.video];
              const video = typeof preview === "object" ? preview : null;
              return (
                <div className="link-row" key={item.line}>
                  <span className="mono">{item.line}</span>
                  <div className="grow min-w-0">
                    <strong>
                      {video?.title || item.provider || "Invalid link"}
                    </strong>
                    {video && (
                      <p>
                        {[
                          video.channel,
                          video.duration && clock(video.duration, true),
                          video.format.toUpperCase(),
                          video.bitrate && Math.round(video.bitrate) + " kbps",
                          video.size &&
                            (video.estimated ? "≈ " : "") + bytes(video.size),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    )}
                    {item.error ? (
                      <p className="warn">{item.error}</p>
                    ) : typeof preview === "string" ? (
                      <p className="warn">Preview failed. {preview}</p>
                    ) : (
                      !video && (
                        <p className="truncate">{lines[item.line - 1]}</p>
                      )
                    )}
                  </div>
                  {loading === item.video ? (
                    <LoaderCircle size={16} className="animate-spin" />
                  ) : (
                    !item.error &&
                    typeof preview !== "string" && (
                      <CircleCheck size={16} color="var(--green)" />
                    )
                  )}
                  <button
                    className="icon"
                    aria-label={"Remove line " + item.line}
                    onClick={() =>
                      edit(
                        lines.filter((_, i) => i !== item.line - 1).join("\n"),
                      )
                    }
                  >
                    <X />
                  </button>
                </div>
              );
            })}
          </div>
          {videos.length > 0 && (
            <label className="check">
              <input
                type="checkbox"
                checked={batch.permitted}
                onChange={(e) => batch.setPermitted(e.target.checked)}
              />
              I have permission to download the audio from{" "}
              {videos.length === 1
                ? "this YouTube video"
                : "all " + videos.length + " YouTube videos"}
              .
            </label>
          )}
        </>
      )}
    </fieldset>
  );
}

export function DownloadList({
  state,
  refresh,
  report,
}: {
  state: State;
  refresh: () => void;
  report: Report;
}) {
  const transfer = state.youtube;
  if (!state.downloads.length && !transfer) return null;
  async function update(item: LinkItem, action: "retry" | "remove") {
    try {
      await api("import/links/" + item.id + "/" + action, "POST");
    } catch (e) {
      report((e as Error).message);
    } finally {
      refresh();
    }
  }
  return (
    <section className="panel pad transfer">
      <h2>
        <Download />
        Link imports
      </h2>
      {transfer && (
        <div className="mt-3">
          <div className="link-header">
            <strong>{transfer.phase}</strong>
            <span className="mono">
              {bytes(transfer.received)}
              {transfer.total
                ? " / " +
                  bytes(transfer.total) +
                  " · " +
                  Math.min(
                    100,
                    Math.floor((100 * transfer.received) / transfer.total),
                  ) +
                  "%"
                : ""}
            </span>
          </div>
          <progress
            aria-label="YouTube transfer"
            max={transfer.total || 1}
            value={transfer.total ? transfer.received : undefined}
          />
        </div>
      )}
      <div className="link-list">
        {state.downloads.map((item) => (
          <div className="link-row" key={item.id}>
            <span className="mono">#{item.id}</span>
            <div className="grow min-w-0">
              <strong>
                {item.provider} · Line {item.line}
                {item.video && " · " + item.video}
                {item.mode &&
                  " · " +
                    {
                      smart: "Smart Auto",
                      captions: "Caption Retrieval",
                      local: "Local Transcription",
                    }[item.mode]}
              </strong>
              {item.diagnostic && (
                <Diagnostics
                  provider={state.youtube_provider}
                  error={item.diagnostic}
                />
              )}
              {item.error && !item.diagnostic && (
                <p className="warn">{item.error}</p>
              )}
            </div>
            <span className={"capitalize " + item.status}>
              {item.mode && item.status === "downloading"
                ? "Processing"
                : item.status}
            </span>
            {item.status === "failed" && (
              <button
                className="plain"
                disabled={!!item.video && !!state.youtube_provider?.remaining}
                onClick={() => update(item, "retry")}
              >
                <RotateCw />
                Retry
              </button>
            )}
            {item.status !== "downloading" && (
              <button
                className="icon"
                aria-label={"Remove import " + item.id}
                onClick={() => update(item, "remove")}
              >
                <X />
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
