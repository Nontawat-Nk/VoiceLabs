import { useState } from "react";
import { FileText } from "lucide-react";
import { api, go } from "./shared";

const labels = {
  rate_limited: "Rate limited",
  unavailable: "Captions unavailable",
  restricted: "Video restricted",
  network: "Network error",
  provider: "Provider error",
  cooldown: "Cooldown active",
};

export type Diagnostic = {
  kind: keyof typeof labels;
  stage: string;
  reason: string;
  exception?: string;
  status?: number;
  retry_after?: number;
  attempt?: number;
  version?: string;
};
export type Provider = {
  remaining: number;
  version: string | null;
  pinned: string | null;
  diagnostic: Diagnostic | null;
};
export function Diagnostics({
  provider,
  error,
}: {
  provider?: Provider;
  error?: Diagnostic | null;
}) {
  const seconds = provider?.remaining || 0;
  const last =
    error?.kind === "cooldown" && provider?.diagnostic
      ? provider.diagnostic
      : error;
  const elapsed =
    last &&
    (last.kind === "rate_limited" ||
      last.kind === "cooldown" ||
      !!last.retry_after) &&
    !seconds;
  return (
    <div className="provider-status">
      {(last || !!seconds) && (
        <p role="status">
          <strong>
            {elapsed ? "Ready to retry" : last && labels[last.kind]}
          </strong>
          {!!seconds && (
            <>
              {" "}
              {last && " · "}Cooldown active · {seconds}s remaining
            </>
          )}
        </p>
      )}
      <details>
        <summary>
          {last ? "Error diagnostics" : "Provider diagnostics"} · yt-dlp{" "}
          {provider?.version || "missing"}
        </summary>
        {last && (
          <>
            <p>
              {labels[last.kind]} · {last.stage} ·{" "}
              {last.status ? "HTTP " + last.status : "No verified HTTP status"}
              {last.exception && " · " + last.exception}
              {last.attempt && " · Attempt " + last.attempt}
            </p>
            <p>{last.reason}</p>
            {last.retry_after != null && (
              <p>Retry-After · {last.retry_after}s</p>
            )}
          </>
        )}
        <p>
          Project version {provider?.pinned || "unknown"} ·{" "}
          {provider?.version && provider.version === provider.pinned
            ? "Installed version matches"
            : "Check installation"}
          . To restore the pinned version, run{" "}
          <code>.\setup.ps1 -Model none</code> and restart VoiceLab. For a newer
          release, update the project pin and lockfile first.
        </p>
      </details>
    </div>
  );
}

export function TranscriptFile({
  busy,
  refresh,
}: {
  busy: (value: string) => void;
  refresh: () => void;
}) {
  const [error, fail] = useState("");
  async function upload(file: File) {
    const data = new FormData();
    data.append("file", file);
    fail("");
    busy("Importing transcript");
    try {
      const result = await api<{ id: number }>(
        "import/transcript",
        "POST",
        data,
      );
      refresh();
      go("editor/" + result.id);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      busy("");
    }
  }
  return (
    <details className="panel pad transcript-file">
      <summary>
        <FileText size={18} /> Import a transcript file · TXT, SRT or VTT
      </summary>
      <p>
        Local only · UTF-8 · Up to 8 MiB. SRT and VTT retain timestamps. TXT
        opens as untimed text.
      </p>
      <input
        type="file"
        aria-label="Choose transcript file"
        accept=".txt,.srt,.vtt"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void upload(file);
        }}
      />
      {error && (
        <p className="warn" role="alert">
          {error}
        </p>
      )}
    </details>
  );
}
