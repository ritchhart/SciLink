import { useEffect, useState } from "react";
import { api, type CampaignNotebook } from "../api";
import { VOCAB } from "../vocabulary";

/** The lab notebook: what happened, in the person's own words.
 *
 * Worth a panel rather than "use a text editor" for two reasons. The
 * notebook is an *ingest source*, so somebody writing "repeated the Dy run
 * at pH 5, plate 2" wants to see what that did to the campaign — which is
 * why the ingested notebook FILES are listed beside the text. And
 * round-tripping a OneDrive path through an external editor is exactly
 * where edits get lost.
 *
 * Two rules the UI enforces rather than suggests:
 *
 * **Appending is the default.** A lab record is added to, not rewritten.
 * "Add an entry" sends only the new text (`append`), so a tab left open
 * since this morning cannot overwrite an afternoon somebody else wrote.
 * Replacing the whole file is possible and explicit.
 *
 * **No agent writes here.** Every write path on the agents' file tools
 * refuses `notebook.md` (`scilink/campaign/guard.py`): a note nobody wrote
 * cannot be told from one they did. This panel is the only writer, and the
 * agents read it. */

const N = VOCAB.campaign.notebook;

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function today(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function NotebookPanel({
  sessionId,
  notebook,
  onSaved,
}: {
  sessionId: string;
  notebook: CampaignNotebook | null;
  onSaved: (n: CampaignNotebook) => void;
}) {
  const [entry, setEntry] = useState("");
  const [full, setFull] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  // The full-text editor starts from the file, and only when it is opened:
  // keeping it in sync with every poll would discard what is being typed.
  useEffect(() => {
    if (full === null) return;
    setSaved(false);
  }, [full]);

  if (!notebook) return <p className="caption">loading…</p>;

  const save = async (text: string, append: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const next = await api.campaignNotebookSave(sessionId, text, append);
      onSaved(next);
      setSaved(true);
      if (append) setEntry("");
      else setFull(next.text);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <section className="tools-section">
        <h4>{N.title}</h4>
        <p className="caption">
          {N.blurb} — <code>{notebook.path}</code>
          {notebook.exists ? ` · ${notebook.bytes} bytes · ${notebook.updated}` : ""}
        </p>
        <p className="caption">
          The agents read this and never write it: a note nobody wrote cannot
          be told from one they did.
        </p>

        {error ? <div className="error-banner">{error}</div> : null}
        {saved && !busy ? <p className="caption">{N.saved}.</p> : null}

        <label className="caption" htmlFor="nb-entry">
          Add an entry
        </label>
        <textarea
          id="nb-entry"
          className="nb-entry"
          rows={6}
          placeholder={N.placeholder}
          value={entry}
          onChange={(e) => setEntry(e.target.value)}
        />
        <div className="card-actions">
          <button
            disabled={busy || !entry.trim()}
            onClick={() => void save(`\n## ${today()}\n\n${entry.trim()}\n`, true)}
          >
            {busy ? "saving…" : `Append under ${today()}`}
          </button>
          <button
            disabled={busy || !entry.trim()}
            onClick={() => void save(entry, true)}
            title="Append exactly what is typed, with no date heading"
          >
            Append as typed
          </button>
        </div>
      </section>

      <section className="tools-section">
        <h4>What is in it</h4>
        {notebook.truncated ? <p className="caption warn">{N.truncated}</p> : null}
        {!notebook.exists ? (
          <p className="caption">{N.empty}</p>
        ) : full === null ? (
          <>
            <pre className="nb-text">{notebook.text}</pre>
            <div className="card-actions">
              <button onClick={() => setFull(notebook.text)}>Edit the whole file</button>
            </div>
          </>
        ) : (
          <>
            <textarea
              className="nb-text nb-edit"
              rows={20}
              value={full}
              onChange={(e) => setFull(e.target.value)}
              spellCheck={false}
            />
            <div className="card-actions">
              <button disabled={busy} onClick={() => void save(full, false)}>
                {busy ? "saving…" : "Replace the file"}
              </button>
              <button disabled={busy} onClick={() => setFull(null)}>
                Cancel
              </button>
            </div>
            <p className="caption">
              Replacing sends the whole file. If somebody added an entry since
              this was opened, appending keeps it and replacing does not.
            </p>
          </>
        )}
      </section>

      {notebook.ingested.length > 0 && (
        <section className="tools-section">
          <h4>Notebook files ingest has read</h4>
          <p className="caption">
            Written by somebody else or dropped in the inbox, and registered as
            records — separate from the narrative above.
          </p>
          <ul className="camp-rows">
            {notebook.ingested.map((f) => (
              <li key={f.id} className="camp-row">
                <code>{f.id}</code>
                <span className="camp-row-name" title={f.path}>
                  {f.path.split("/").pop()}
                </span>
                <span className="caption">{f.kind}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
