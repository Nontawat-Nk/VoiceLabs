import { useState, useEffect, useLayoutEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  House,
  Plus,
  AudioLines,
  FileText,
  ListMusic,
  Boxes,
  Cpu,
  SettingsIcon,
  Activity,
  Info,
  HardDrive,
  PanelLeft,
  ChevronRight,
  ShieldCheck,
  X,
  Menu,
  Sun,
  Moon,
  Monitor,
} from "lucide-react";
import { State, api, go, pending, pendingDownload } from "./shared";
import { Overview, New, Library } from "./workspace";
import { Models, Hardware, Settings, About, ActivityLog } from "./system";
import { Editor } from "./editor";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/noto-sans-thai";
import "./style.css";
import "./signal.css";

const pages = [
  ["overview", "Home", House],
  ["new", "New Transcript", Plus],
  ["recordings", "Recordings", AudioLines],
  ["editor", "Transcripts", FileText],
  ["queue", "Queue", ListMusic],
  ["settings", "General", SettingsIcon],
  ["models", "AI Models", Boxes],
  ["hardware", "Hardware", Cpu],
  ["storage", "Storage", HardDrive],
  ["activity", "Activity", Activity],
  ["about", "About", Info],
] as const;
const themes = [
  ["dark", Moon],
  ["light", Sun],
  ["system", Monitor],
] as const;
function App() {
  const [theme, setTheme] = useState(
    () => localStorage.getItem("voicelab.theme") || "dark",
  );
  useLayoutEffect(() => {
    const media = matchMedia("(prefers-color-scheme: dark)");
    function apply() {
      document.documentElement.dataset.theme =
        theme === "system" ? (media.matches ? "dark" : "light") : theme;
    }
    apply();
    localStorage.setItem("voicelab.theme", theme);
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);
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
    !!state?.youtube_provider?.remaining ||
    !!state?.youtube ||
    state?.downloads.some(pendingDownload) ||
    state?.jobs.some(pending) ||
    state?.models.some((m) => m.downloaded !== null);
  useEffect(() => {
    const id = setInterval(refresh, busy ? 1100 : 5500);
    return () => clearInterval(id);
  }, [busy]);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!menu) return;
    document.querySelector<HTMLElement>("aside a")?.focus();
    const desktop = matchMedia("(min-width:961px)");
    function close() {
      toggle(false);
      requestAnimationFrame(() => opener.current?.focus());
    }
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    desktop.addEventListener("change", close);
    window.addEventListener("keydown", escape);
    return () => {
      desktop.removeEventListener("change", close);
      window.removeEventListener("keydown", escape);
    };
  }, [menu]);
  if (!state)
    return (
      <div className="loading" role="status">
        <img width={44} alt="" src="/mark.svg" />
        <div className="skeleton" />
        {offline ? "Waiting for the local server…" : "Opening VoiceLabs…"}
      </div>
    );
  const [key, id] = hash.slice(1).split("/");
  const [page, label] = pages.find(([k]) => k === key) || pages[0];
  const inSettings = pages.slice(5).some(([k]) => page === k);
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
            links={id === "links"}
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
      case "storage":
      case "settings":
        return (
          <Settings
            key={page}
            storage={page === "storage"}
            theme={theme}
            setTheme={setTheme}
            {...props}
          />
        );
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
      <aside
        onClick={(e) => {
          if ((e.target as Element).closest("a")) toggle(false);
        }}
      >
        <a className="brand" href="#overview" aria-label="VoiceLabs Home">
          <img src="/mark.svg" width={36} alt="" />
          <span>
            VoiceLabs<small>Private workspace</small>
          </span>
        </a>
        <a
          className="primary create"
          href="#new"
          aria-label="New Transcript"
          title="New Transcript"
        >
          <Plus />
          <span>New Transcript</span>
        </a>
        <nav aria-label="Workspace">
          {pages
            .slice(0, 5)
            .filter(([k]) => k !== "new")
            .map(([k, title, Icon]) => (
              <a
                key={k}
                href={"#" + k}
                title={title}
                aria-label={title}
                aria-current={page === k ? "page" : undefined}
              >
                <Icon />
                <span>{title}</span>
                {k === "queue" && count > 0 && <b>{count}</b>}
              </a>
            ))}
        </nav>
        <nav aria-label="Preferences">
          <a
            href="#settings"
            aria-current={inSettings ? "page" : undefined}
            title="Settings"
            aria-label="Settings"
          >
            <SettingsIcon />
            <span>Settings</span>
          </a>
        </nav>
        <a
          className="engine"
          href={ready ? "#hardware" : "#models"}
          title={
            offline ? "Disconnected" : ready ? "Engine ready" : "Model required"
          }
        >
          <i className={"dot " + (ready && !offline ? "" : "warn")} />
          <span>
            {offline
              ? "Disconnected"
              : running
                ? "Transcribing"
                : ready
                  ? "Engine ready"
                  : "Model required"}
          </span>
        </a>
      </aside>
      <div className="body" inert={menu}>
        <div className="top">
          <button
            className="icon desktop"
            aria-label="Toggle sidebar"
            title="Toggle sidebar"
            onClick={() => collapse(!collapsed)}
          >
            <PanelLeft />
          </button>
          <button
            className="icon mobile"
            ref={opener}
            aria-label="Menu"
            onClick={() => toggle(true)}
          >
            <Menu />
          </button>
          <span className="crumb">
            {inSettings ? "Settings" : "Workspace"} <ChevronRight size={14} />
          </span>
          <strong>{label}</strong>
          <div className="grow" />
          <span className="privacy">
            <ShieldCheck /> Local processing
          </span>
          <div className="themes" role="group" aria-label="Appearance">
            {themes.map(([name, Icon]) => (
              <button
                key={name}
                title={name + " theme"}
                aria-label={name + " theme"}
                aria-pressed={theme === name}
                onClick={() => setTheme(name)}
              >
                <Icon />
              </button>
            ))}
          </div>
        </div>
        <main>
          {inSettings && (
            <nav className="settings-tabs" aria-label="Settings sections">
              {pages.slice(5).map(([k, title, Icon]) => (
                <a
                  key={k}
                  href={"#" + k}
                  aria-current={page === k ? "page" : undefined}
                >
                  <Icon />
                  {title}
                </a>
              ))}
            </nav>
          )}
          {content()}
        </main>
      </div>
      {message && (
        <div role="status" className="toast">
          {message}
          <button aria-label="Dismiss" onClick={() => toast("")}>
            <X size={18} />
          </button>
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
