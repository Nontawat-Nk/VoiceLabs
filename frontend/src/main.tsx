import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  SquarePlus,
  FolderClosed,
  FileText,
  ListMusic,
  Boxes,
  Cpu,
  Settings2,
  Activity,
  Info,
  HardDrive,
  PanelLeft,
  ChevronRight,
  ShieldCheck,
  X,
  Menu,
  CircleHelp,
} from "lucide-react";
import { State, api, go, bytes, pending, pendingDownload } from "./shared";
import { Overview, New, Library } from "./workspace";
import { Models, Hardware, Settings, About, ActivityLog } from "./system";
import { Editor } from "./editor";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./style.css";
import "./signal.css";

const pages = [
  ["overview", "Overview", LayoutDashboard],
  ["new", "New transcription", SquarePlus],
  ["recordings", "Recordings", FolderClosed],
  ["editor", "Transcript workspace", FileText],
  ["queue", "Processing queue", ListMusic],
  ["models", "Model manager", Boxes],
  ["hardware", "Hardware diagnostics", Cpu],
  ["settings", "Settings", Settings2],
  ["activity", "Activity log", Activity],
  ["about", "About", Info],
] as const;
function App() {
  const [state, set] = useState<State>();
  const [hash, route] = useState(location.hash);
  const [files, setFiles] = useState<File[]>([]);
  const [offline, error] = useState(false);
  const [message, toast] = useState("");
  const [menu, toggle] = useState(false);
  const [collapsed, collapse] = useState(false);
  const timer = useRef(0),
    loadId = useRef(0);
  const report = (msg: string) => {
    toast(msg);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => toast(""), 6500);
  };
  const refresh = () => {
    const request = ++loadId.current;
    api<State>("state")
      .then((data) => {
        if (loadId.current === request) {
          set(data);
          error(false);
        }
      })
      .catch(() => error(true));
  };
  useEffect(() => {
    function change() {
      route(location.hash);
      toggle(false);
      window.scrollTo(0, 0);
      refresh();
    }
    window.addEventListener("hashchange", change);
    change();
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const busy =
    !!state?.youtube ||
    state?.downloads.some(pendingDownload) ||
    state?.jobs.some(pending) ||
    state?.models.some((m) => m.downloaded !== null);
  useEffect(() => {
    const id = setInterval(refresh, busy ? 1100 : 5500);
    return () => clearInterval(id);
  }, [busy]);
  if (!state)
    return (
      <div className="loading">
        <img width={44} src="/mark.svg" />
        {offline ? "Waiting for the local server…" : "Opening VoiceLab…"}
      </div>
    );
  const [key, id] = hash.slice(1).split("/");
  const [page, label] = pages.find(([k]) => k === key) || pages[0];
  const props = { state, report, refresh };
  const count =
    state.jobs.filter(pending).length +
    state.downloads.filter(pendingDownload).length;
  const running = state.jobs.find((j) => j.status === "processing");
  const model = running?.options.model || state.preferences.defaults.model;
  const ready = state.models.find((m) => m.name === model)?.ready;
  function content() {
    switch (page) {
      case "overview":
        return (
          <Overview
            state={state!}
            add={(f) => {
              setFiles(f);
              go("new");
            }}
          />
        );
      case "new":
        return (
          <New
            key={hash}
            {...props}
            files={files}
            setFiles={setFiles}
            source={state!.jobs.find((j) => j.id === +id)}
          />
        );
      case "recordings":
        return <Library key={page} {...props} />;
      case "editor":
        return id ? (
          <Editor key={id} id={+id} report={report} />
        ) : (
          <Library key={page} {...props} editor />
        );
      case "queue":
        return <Library key={page} {...props} queue />;
      case "models":
        return <Models {...props} />;
      case "hardware":
        return <Hardware {...props} />;
      case "settings":
        return <Settings {...props} />;
      case "activity":
        return <ActivityLog {...props} />;
      case "about":
        return <About {...props} />;
    }
  }
  return (
    <div
      className={`shell ${menu ? "menu" : ""} ${collapsed ? "collapsed" : ""}`}
    >
      {menu && (
        <button
          className="scrim"
          onClick={() => toggle(false)}
          aria-label="Close menu"
        />
      )}
      <aside>
        <a className="brand" href="#overview">
          <img src="/mark.svg" width={34} alt="" />
          VoiceLab
        </a>
        <nav>
          {["Workspace", "System"].map((group, n) => (
            <div key={group}>
              <h4>{group}</h4>
              {pages.slice(n * 5, n * 5 + 5).map(([k, title, Icon]) => (
                <a
                  key={k}
                  href={"#" + k}
                  title={title}
                  onClick={() => toggle(false)}
                  className={page === k ? "selected" : ""}
                >
                  <Icon />
                  {title}
                  {k === "queue" && count > 0 && <b>{count}</b>}
                </a>
              ))}
            </div>
          ))}
        </nav>
        <div className="storage">
          <p>
            <HardDrive size={17} />
            Local storage
          </p>
          <progress max={state.disk || state.usage || 1} value={state.usage} />
          <small>{bytes(state.usage)} used</small>
        </div>
      </aside>
      <div className="body">
        <div className="top">
          <button
            className="icon desktop"
            aria-label="Toggle sidebar"
            onClick={() => collapse(!collapsed)}
          >
            <PanelLeft />
          </button>
          <button
            className="icon mobile"
            aria-label="Menu"
            onClick={() => toggle(!menu)}
          >
            <Menu />
          </button>
          <span className="crumb">
            {pages.slice(0, 5).some(([k]) => k === page)
              ? "Workspace"
              : "System"}
            <ChevronRight size={14} />
          </span>
          <strong>{label}</strong>
          <div className="grow" />
          <span className="privacy">
            <ShieldCheck size={17} />
            Local processing
          </span>
          <a href="#hardware" className="hardware">
            <i className={"dot " + (offline ? "warn" : "")} />
            {offline
              ? "Disconnected"
              : state.hardware.cuda
                ? "GPU available"
                : "CPU ready"}
          </a>
          <a className="help" href="#about" aria-label="About VoiceLab">
            <CircleHelp size={19} />
          </a>
        </div>
        <main>{content()}</main>
        <footer>
          <span>
            <i className={"dot " + (ready && !offline ? "" : "warn")} />
            {offline
              ? "Server unavailable"
              : ready
                ? "Faster Whisper"
                : "Model required"}
          </span>
          <span>{model}</span>
          <span>
            {(
              running?.device ||
              state.default_device ||
              state.hardware.device
            ).toUpperCase()}
          </span>
          <div className="grow" />v{state.version}
        </footer>
      </div>
      {message && (
        <div role="status" className="toast">
          {message}
          <button onClick={() => toast("")}>
            <X size={18} />
          </button>
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
