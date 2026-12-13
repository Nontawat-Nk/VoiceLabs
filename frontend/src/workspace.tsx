import { TranscriptFile } from "./provider";
import { useEffect, useState } from "react";
import { YouTubeImport } from "./youtube";
import { DownloadList, LinkInput, useLinks } from "./links";
import {
  Plus,
  Video,
  ArrowRight,
  AudioLines,
  Captions,
  Ellipsis,
  ListMusic,
  FileAudio2,
  X,
  Trash2,
  RotateCw,
  Search,
  ChevronRight,
  SlidersHorizontal,
  Activity,
  Play,
  LoaderCircle,
  Link2,
} from "lucide-react";
import {
  State,
  Job,
  Report,
  api,
  go,
  unique,
  completed,
  pending,
  pendingDownload,
  clock,
  bytes,
  language,
  date,
  Title,
  Drop,
  Empty,
  Badge,
  OptionsForm,
  sourceLabels,
} from "./shared";

type Props = { state: State; report: Report; refresh: () => void };
const open = (j: Job) => go(completed(j) ? "editor/" + j.id : "queue");
const sum = (jobs: Job[], field: "duration" | "elapsed") =>
  jobs.reduce((n, j) => n + j[field], 0);

export function Overview({
  state,
  add,
}: {
  state: State;
  add: (files: File[]) => void;
}) {
  const jobs = state.jobs,
    recs = unique(jobs).sort((a, b) => b.imported - a.imported);
  const active =
    jobs.find((j) => j.status === "processing") || jobs.find(pending);
  const waiting = state.downloads.filter(pendingDownload).length;
  return (
    <div className="home">
      <div className="hero">
        <h1>
          Turn your voice into words<span>.</span>
        </h1>
        <p>Capture ideas. Transcribe anything. Keep it private.</p>
      </div>
      <Drop add={add} home />
      {(active || waiting > 0) && (
        <a className="now" href="#queue">
          <LoaderCircle className="animate-spin" />
          <span className="truncate">
            {active ? active.name : waiting + " pending downloads"}
          </span>
          {active && (
            <>
              <progress
                aria-label="Transcription progress"
                max={active.duration}
                value={active.position}
              />
              <Badge status={active.status} />
            </>
          )}
          <ArrowRight />
        </a>
      )}
      <section className="recent">
        <header>
          <h2>Recent recordings</h2>
          <a href="#recordings">
            View all <ArrowRight size={16} />
          </a>
        </header>
        {recs.length ? (
          recs.slice(0, 5).map((j) => <Recording key={j.id} j={j} />)
        ) : (
          <Empty
            icon={FileAudio2}
            title="No recordings yet"
            sub="Your recordings will appear here after import."
          />
        )}
      </section>
      {!!recs.length && (
        <a className="activity" href="#activity">
          <Activity size={16} />
          Activity · {recs.length} recordings ·{" "}
          {clock(sum(recs, "duration"), true)} audio ·{" "}
          {jobs.filter(completed).length} transcripts
        </a>
      )}
    </div>
  );
}

function Recording({ j }: { j: Job }) {
  return (
    <button className="record" onClick={() => open(j)}>
      <span className="chip-icon">
        {j.has_audio === false ? (
          <Captions size={20} />
        ) : (
          <AudioLines size={20} />
        )}
      </span>
      <div className="grow min-w-0">
        <h3 className="truncate" title={j.name}>
          {j.has_audio === false ? j.name.replace(/\.json3$/, "") : j.name}
        </h3>
        <p>
          {j.ext === ".txt" ? "Untimed text" : clock(j.duration)} ·{" "}
          {language(j.language || j.options.language)}
          {j.provenance && <> · {sourceLabels[j.provenance.source]}</>}
          <span className="short-date">{date(j.created).split(",")[0]}</span>
        </p>
      </div>
      <span className="created">{date(j.created)}</span>
      <Badge status={j.status} />
      <ChevronRight size={16} />
    </button>
  );
}

export function New({
  state,
  files,
  setFiles,
  report,
  refresh,
  source,
  links,
}: {
  files: File[];
  setFiles: (f: File[]) => void;
  source?: Job;
  links: boolean;
} & Props) {
  const [o, set] = useState(source?.options || state.preferences.defaults);
  const [tab, setTab] = useState(links ? "links" : "files");
  const fromLink = tab === "links";
  const batch = useLinks(state.youtube_provider, refresh);
  const [processing, busy] = useState("");
  const [errors, show] = useState<string[]>([]);
  if (source && source.has_audio === false)
    return (
      <p>
        This transcript has no audio. <a href="#new">Start a new import</a>
      </p>
    );
  async function start() {
    let ok = 0;
    const failed: File[] = [],
      messages: string[] = [];
    show([]);
    try {
      if (source) {
        busy("Queuing…");
        await api("jobs/" + source.id + "/retry", "POST", o);
        ok++;
      } else if (fromLink) {
        if (!batch.submission) return;
        busy("Queuing links…");
        const { links, permitted, count } = batch.submission;
        const { added } = await api<{ added: number }>("import/links", "POST", {
          links,
          options: o,
          permitted,
        });
        if (added < count)
          report(added + " added. Other links are already in the queue.");
      } else
        for (const [i, file] of files.entries()) {
          busy("Importing " + (i + 1) + " of " + files.length);
          const data = new FormData();
          data.append("file", file);
          data.append("options", JSON.stringify(o));
          try {
            await api("import", "POST", data);
            ok++;
          } catch (err) {
            messages.push(file.name + " — " + (err as Error).message);
            failed.push(file);
          }
        }
      if (!source && !fromLink) setFiles(failed);
      refresh();
      show(messages);
      if (!messages.length) go("queue");
      else if (ok) report(ok + " queued. Check remaining files.");
    } catch (e) {
      show([(e as Error).message]);
    } finally {
      busy("");
    }
  }
  return (
    <>
      <Title
        title="New Transcript"
        sub="Import a transcript or transcribe audio on this computer."
      />
      <fieldset disabled={!!processing} className="stack workflow">
        <h2>
          <b>1</b>Import recording
        </h2>
        {source ? (
          <section className="panel pad">
            <h3>{source.name}</h3>
            <p>A new job will preserve the existing transcript.</p>
          </section>
        ) : (
          <>
            <div
              className="source-picker"
              role="group"
              aria-label="Recording source"
            >
              <button
                aria-pressed={tab === "files"}
                onClick={() => {
                  setTab("files");
                  show([]);
                }}
              >
                <FileAudio2 />
                Local files
              </button>
              <button
                aria-pressed={fromLink}
                onClick={() => {
                  setTab("links");
                  show([]);
                }}
              >
                <Link2 />
                Paste links
              </button>
              <button
                aria-pressed={tab === "youtube"}
                onClick={() => {
                  setTab("youtube");
                  show([]);
                }}
              >
                <Video />
                YouTube
              </button>
            </div>
            {fromLink && <LinkInput batch={batch} />}
            {tab === "files" && (
              <Drop
                add={(next) => {
                  setFiles([...files, ...next]);
                  show([]);
                }}
              />
            )}
            {tab === "files" && !files.length && (
              <TranscriptFile busy={busy} refresh={refresh} />
            )}
            {tab === "files" && files.length > 0 && (
              <section className="panel">
                {files.map((f, i) => (
                  <div key={i} className="record">
                    <FileAudio2 size={19} />
                    <span className="grow truncate">{f.name}</span>
                    <p>{bytes(f.size)}</p>
                    <button
                      aria-label={"Remove " + f.name}
                      className="icon"
                      onClick={() => setFiles(files.filter((_, n) => i !== n))}
                    >
                      <X />
                    </button>
                  </div>
                ))}
              </section>
            )}
          </>
        )}
        {tab === "youtube" ? (
          <YouTubeImport
            report={report}
            state={state}
            options={o}
            set={set}
            refresh={refresh}
            processing={processing}
            busy={busy}
          />
        ) : (
          <>
            {errors.map((msg, i) => (
              <p key={i} className="warn" role="alert">
                {msg}
              </p>
            ))}
            <section className="panel pad">
              <h2>
                <b>2</b>Configure transcription
              </h2>
              <OptionsForm options={o} set={set} models={state.models} />
            </section>
            <div className="toolbar">
              <h2 className="grow">
                <b>3</b>Start transcription
              </h2>
              <button
                className="primary"
                disabled={
                  (!source && (fromLink ? !batch.submission : !files.length)) ||
                  !state.models.find((m) => m.name === o.model)?.ready
                }
                onClick={start}
              >
                {processing ? (
                  <LoaderCircle className="animate-spin" />
                ) : (
                  <Play />
                )}
                {processing ||
                  (fromLink
                    ? !batch.ready.length
                      ? "Queue links"
                      : batch.ready.length === 1
                        ? "Queue 1 link"
                        : "Queue " + batch.ready.length + " links"
                    : "Start transcription")}
              </button>
            </div>
          </>
        )}
      </fieldset>
    </>
  );
}
type PreviewLine = { sequence: number; start: number; text: string };
function Preview({ job }: { job: Job }) {
  const [recent, setRecent] = useState<PreviewLine[]>([]);
  useEffect(() => {
    let current = true;
    if (job.position)
      api<{ segments: PreviewLine[] }>("jobs/" + job.id)
        .then((result) => {
          if (current) setRecent(result.segments.slice(-3));
        })
        .catch(() => {});
    return () => {
      current = false;
    };
  }, [job.id, job.position]);
  return (
    <div className="preview">
      <h3>
        Live transcript{" "}
        <span className="mono">
          {clock(job.position, true)} / {clock(job.duration, true)}
        </span>
      </h3>
      {!recent.length ? (
        <p>Listening for speech…</p>
      ) : (
        recent.map((s) => (
          <div key={s.sequence}>
            <span className="mono">{clock(s.start, true)}</span>
            {s.text}
          </div>
        ))
      )}
    </div>
  );
}
export function Library({
  state,
  report,
  refresh,
  queue = false,
  editor = false,
}: Props & { queue?: boolean; editor?: boolean }) {
  const [compact, density] = useState(false);
  const [q, search] = useState("");
  const [filter, setFilter] = useState("all");
  const all = queue
    ? [
        ...state.jobs.filter(pending).reverse(),
        ...state.jobs.filter((j) => !pending(j)),
      ]
    : editor
      ? state.jobs.filter(completed)
      : unique(state.jobs);
  const list = all.filter(
    (j) =>
      j.name.toLowerCase().includes(q.toLowerCase()) &&
      (filter === "all" || j.status === filter),
  );
  async function action(j: Job, op: string) {
    try {
      if (op === "delete") {
        if (
          !confirm(
            "Delete “" +
              j.name +
              "” and all its jobs, edits and transcripts from VoiceLabs? The source file outside VoiceLabs will be kept.",
          )
        )
          return;
        await api(
          "recordings/" + j.recording + "?confirm=" + j.recording,
          "DELETE",
        );
      } else await api("jobs/" + j.id + "/" + op, "POST");
      report(
        op === "delete"
          ? "Recording deleted."
          : op === "cancel"
            ? "Cancellation requested."
            : "Retry queued.",
      );
      refresh();
    } catch (e) {
      report((e as Error).message);
    }
  }
  return (
    <>
      <Title
        title={
          queue ? "Processing queue" : editor ? "Transcripts" : "Recordings"
        }
        sub={
          queue
            ? "Jobs run one at a time to limit memory use."
            : editor
              ? "Select a completed transcript to review or edit."
              : "Audio and transcript history on this computer."
        }
      >
        <button className="primary mobile" onClick={() => go("new")}>
          <Plus />
          New Transcript
        </button>
      </Title>
      {queue && (
        <DownloadList state={state} refresh={refresh} report={report} />
      )}
      <div className="toolbar">
        <div className="search">
          <Search />
          <input
            value={q}
            aria-label="Find by filename"
            placeholder="Find by filename"
            onChange={(e) => search(e.target.value)}
          />
        </div>
        <button
          className="icon"
          aria-label="Compact rows"
          aria-pressed={compact}
          title="Compact rows"
          onClick={() => density(!compact)}
        >
          <ListMusic />
        </button>
        {!editor && (
          <select
            aria-label="Job status"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            {[
              "all",
              "queued",
              "processing",
              "completed",
              "cancelled",
              "failed",
            ].map((s) => (
              <option key={s} value={s}>
                {s === "all" ? "All statuses" : s[0].toUpperCase() + s.slice(1)}
              </option>
            ))}
          </select>
        )}
      </div>
      <section className={compact ? "library compact" : "library"}>
        {!list.length ? (
          <Empty
            icon={queue ? Activity : FileAudio2}
            title={
              all.length
                ? "No results"
                : queue
                  ? state.downloads.some(pendingDownload)
                    ? "Waiting for recordings"
                    : "Queue is empty"
                  : editor
                    ? "No completed transcripts"
                    : "No recordings yet"
            }
            sub={
              all.length
                ? "Try a different search."
                : queue && state.downloads.some(pendingDownload)
                  ? "Imported recordings will appear here."
                  : "Import a recording to get started."
            }
          />
        ) : (
          list.map((j) => (
            <div className="job" key={j.id}>
              <Recording j={j} />
              {queue && (
                <>
                  {pending(j) && (
                    <div className="progress">
                      <progress
                        aria-label={"Progress for " + j.name}
                        max={j.duration}
                        value={j.position}
                      />
                      <span>
                        {Math.floor((100 * j.position) / j.duration)}%
                      </span>
                    </div>
                  )}
                  {j.has_audio !== false ? (
                    <details className="diagnostics">
                      <summary>Job details</summary>
                      <div className="metrics">
                        <span>Job #{j.id}</span>
                        <span>{j.options.model}</span>
                        <span>
                          {j.device?.toUpperCase() || j.options.device}{" "}
                          {j.compute}
                        </span>
                        <span>Time {clock(j.elapsed)}</span>
                        <span>
                          Speed{" "}
                          {j.elapsed
                            ? (j.position / j.elapsed).toFixed(2) + "×"
                            : "—"}
                        </span>
                        <span>
                          RTF{" "}
                          {j.position
                            ? (j.elapsed / j.position).toFixed(3)
                            : "—"}
                        </span>
                        <span>
                          Language {language(j.language || j.options.language)}
                        </span>
                      </div>
                    </details>
                  ) : (
                    <p className="diagnostics">
                      {j.provenance
                        ? "Captions only · Retrieved in " +
                          j.elapsed.toFixed(1) +
                          " s"
                        : "Imported transcript · " +
                          j.ext.slice(1).toUpperCase()}
                    </p>
                  )}
                  {j.status === "processing" && <Preview job={j} />}
                  {(j.error || j.note) && (
                    <p
                      className={
                        !j.error && j.device === "cuda" ? "mx-5" : "warn mx-5"
                      }
                    >
                      {j.error || j.note}
                    </p>
                  )}
                </>
              )}
              <details className="row-actions">
                <summary aria-label={"Actions for " + j.name} title="Actions">
                  <Ellipsis />
                </summary>
                <div className="actions">
                  {pending(j) ? (
                    <button onClick={() => action(j, "cancel")}>
                      <X />
                      Cancel
                    </button>
                  ) : (
                    <>
                      {completed(j) ? (
                        <button onClick={() => open(j)}>
                          Open transcript
                          <ArrowRight />
                        </button>
                      ) : (
                        <button onClick={() => action(j, "retry")}>
                          <RotateCw />
                          Retry
                        </button>
                      )}
                      {j.has_audio !== false && (
                        <button onClick={() => go("new/" + j.id)}>
                          <SlidersHorizontal />
                          Run again
                        </button>
                      )}
                      {!queue && !editor && (
                        <button
                          className="danger"
                          onClick={() => action(j, "delete")}
                        >
                          <Trash2 />
                          Delete
                        </button>
                      )}
                    </>
                  )}
                </div>
              </details>
            </div>
          ))
        )}
      </section>
    </>
  );
}
