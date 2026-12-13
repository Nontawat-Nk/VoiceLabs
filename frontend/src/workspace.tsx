import { useEffect, useState } from "react";
import { DownloadList, LinkInput, useLinks } from "./links";
import {
  Plus,
  ArrowRight,
  AudioLines,
  Clock3,
  CircleCheck,
  ListMusic,
  FileAudio2,
  X,
  Trash2,
  RotateCw,
  Search,
  ChevronRight,
  SlidersHorizontal,
  Cpu,
  Activity,
  Play,
  ArrowUpRight,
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
  Rows,
  OptionsForm,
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
  const done = jobs.filter(completed),
    elapsed = sum(done, "elapsed");
  const stats = [
    { name: "Recordings", value: recs.length, icon: AudioLines, color: "cyan" },
    {
      name: "Audio duration",
      value: clock(sum(recs, "duration"), true),
      icon: Clock3,
      color: "purple",
    },
    {
      name: "Transcribed",
      value: unique(done).length,
      icon: CircleCheck,
      color: "green",
    },
    {
      name: "Pending jobs",
      value: jobs.filter(pending).length,
      icon: ListMusic,
      color: "amber",
    },
  ];
  const active = jobs.find((j) => j.status === "processing");
  const opt = active?.options || state.preferences.defaults;
  const ready = state.models.find((m) => m.name === opt.model)?.ready;
  const device = active?.device || state.default_device;
  return (
    <>
      <Title title="Overview" sub="Your local transcription workspace.">
        <button className="primary" onClick={() => go("new")}>
          <Plus />
          New transcription
        </button>
      </Title>
      <div className="stats">
        {stats.map((s) => (
          <div key={s.name} className={"panel stat " + s.color}>
            <div className="stat-icon">
              <s.icon size={21} />
            </div>
            <div>
              <p>{s.name}</p>
              <strong>{s.value}</strong>
            </div>
          </div>
        ))}
      </div>
      <Drop add={add} />
      <div className="columns">
        <section className="panel">
          <header>
            <h2>Recent recordings</h2>
            <a href="#recordings">
              View all <ArrowRight size={15} />
            </a>
          </header>
          {!recs.length ? (
            <Empty
              icon={FileAudio2}
              title="No recordings yet"
              sub="Import an audio file to see it here."
            />
          ) : (
            recs.slice(0, 5).map((j) => <Recording key={j.id} j={j} />)
          )}
        </section>
        <section className="panel engine">
          <header>
            <h2>Transcription engine</h2>
            <a aria-label="Hardware diagnostics" href="#hardware">
              <ArrowUpRight size={18} />
            </a>
          </header>
          <div className="engine-main">
            <span className="chip-icon">
              <Cpu size={21} />
            </span>
            <div>
              <strong>Faster Whisper</strong>
              <p>
                {active
                  ? "Processing"
                  : ready
                    ? "Ready to transcribe"
                    : "Download required"}
              </p>
            </div>
            <i className={ready ? "dot" : "dot warn"} />
          </div>
          <Rows
            items={[
              [
                active ? "Active model" : "Default model",
                <a href="#models">{opt.model}</a>,
              ],
              ["Device", device === "cuda" ? "GPU · CUDA" : "CPU"],
              ["Processing time", clock(sum(jobs, "elapsed"), true)],
              [
                "Avg. speed",
                elapsed
                  ? (sum(done, "duration") / elapsed).toFixed(2) + "×"
                  : "—",
              ],
            ]}
          />
        </section>
      </div>
    </>
  );
}

function Recording({ j }: { j: Job }) {
  return (
    <button className="record" onClick={() => open(j)}>
      <span className="chip-icon">
        <AudioLines size={20} />
      </span>
      <div className="grow min-w-0">
        <h3 className="truncate">{j.name}</h3>
        <p>
          {date(j.created)} · {clock(j.duration)} · {j.options.model}
          {j.options.enhancement === "compare"
            ? " · A/B"
            : j.options.enhancement === "analyze"
              ? " · Analyzed"
              : ""}
        </p>
      </div>
      <span className="lang">{language(j.language || j.options.language)}</span>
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
}: { files: File[]; setFiles: (f: File[]) => void; source?: Job } & Props) {
  const [o, set] = useState(source?.options || state.preferences.defaults);
  const [fromLink, setFromLink] = useState(false);
  const batch = useLinks();
  const [processing, busy] = useState("");
  const [errors, show] = useState<string[]>([]);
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
        title="New transcription"
        sub="Transcribe on this computer in the original spoken language."
      />
      <fieldset disabled={!!processing} className="stack">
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
                aria-pressed={!fromLink}
                onClick={() => {
                  setFromLink(false);
                  show([]);
                }}
              >
                <FileAudio2 />
                Local files
              </button>
              <button
                aria-pressed={fromLink}
                onClick={() => {
                  setFromLink(true);
                  show([]);
                }}
              >
                <Link2 />
                Paste links
              </button>
            </div>
            {fromLink && <LinkInput batch={batch} />}
            {!fromLink && (
              <Drop
                add={(next) => {
                  setFiles([...files, ...next]);
                  show([]);
                }}
              />
            )}
            {!fromLink && files.length > 0 && (
              <section className="panel">
                {files.map((f, i) => (
                  <div key={i} className="record">
                    <FileAudio2 size={19} />
                    <span className="grow truncate">{f.name}</span>
                    <p>{bytes(f.size)}</p>
                    <button
                      aria-label="Remove"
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
        {errors.map((msg, i) => (
          <p key={i} className="warn" role="alert">
            {msg}
          </p>
        ))}
        <section className="panel pad">
          <h2>
            <SlidersHorizontal />
            Transcription settings
          </h2>
          <OptionsForm options={o} set={set} models={state.models} />
        </section>
        <div className="flex justify-end">
          <button
            className="primary"
            disabled={
              (!source && (fromLink ? !batch.submission : !files.length)) ||
              !state.models.find((m) => m.name === o.model)?.ready
            }
            onClick={start}
          >
            {processing ? <LoaderCircle className="animate-spin" /> : <Play />}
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
              "” and all its jobs, edits and transcripts from VoiceLab? The source file outside VoiceLab will be kept.",
          )
        )
          return;
        await api(
          "recordings/" + j.recording + "?confirm=" + j.recording,
          "DELETE",
        );
      } else await api("jobs/" + j.id + "/" + op, "POST");
      refresh();
    } catch (e) {
      report((e as Error).message);
    }
  }
  return (
    <>
      <Title
        title={
          queue
            ? "Processing queue"
            : editor
              ? "Transcript workspace"
              : "Recordings"
        }
        sub={
          queue
            ? "Jobs run one at a time to limit memory use."
            : editor
              ? "Select a completed transcript to review or edit."
              : "Audio and transcript history on this computer."
        }
      >
        <button className="primary" onClick={() => go("new")}>
          <Plus />
          New transcription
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
            placeholder="Find by filename"
            onChange={(e) => search(e.target.value)}
          />
        </div>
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
      <section className="panel">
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
                      <progress max={j.duration} value={j.position} />
                      <span>
                        {Math.floor((100 * j.position) / j.duration)}%
                      </span>
                    </div>
                  )}
                  <div className="metrics">
                    <span>Job #{j.id}</span>
                    <span>{j.options.model}</span>
                    <span>
                      {j.device?.toUpperCase() || j.options.device} {j.compute}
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
                      {j.position ? (j.elapsed / j.position).toFixed(3) : "—"}
                    </span>
                    <span>
                      Language {language(j.language || j.options.language)}
                    </span>
                  </div>
                  {j.status === "processing" && <Preview job={j} />}
                  {(j.error || j.note) && (
                    <p className="warn mx-5">{j.error || j.note}</p>
                  )}
                </>
              )}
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
                    <button onClick={() => go("new/" + j.id)}>
                      <SlidersHorizontal />
                      Run again
                    </button>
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
            </div>
          ))
        )}
      </section>
    </>
  );
}
