import { useCallback, useEffect, useState } from "react";
import {
  api,
  type CampaignBrowse,
  type CampaignFile,
  type CampaignKind,
  type CampaignNotebook,
  type CampaignQuestions,
  type CampaignRecord,
  type CampaignRecordView,
  type CampaignSnapshot,
  type CampaignTables,
} from "../api";
import { VOCAB } from "../vocabulary";
import { PreviewBody } from "./FilePreview";
import { NotebookPanel } from "./NotebookPanel";

/** The campaign: what this session is about, as a state view.
 *
 * Deliberately NOT a database browser first. The problem the campaign layer
 * exists for is that progress gets lost, so the landing view answers "where
 * does this stand" — counts and progress per kind, what is waiting on a
 * person, what was produced most recently — and the record browser is the
 * second view, the notebook the third.
 *
 * Nothing here computes what it shows: every number comes from a view in
 * `scilink/campaign/views.py`, which `scilink campaign --json` prints
 * verbatim, so the terminal and this panel cannot disagree. Words come from
 * VOCAB.campaign (scilink/ui/vocabulary.py), never from literals here. */

const C = VOCAB.campaign;
const KINDS: CampaignKind[] = ["batch", "sample", "experiment", "datafile", "result"];
const TRAYS = ["unplaced", "needs_review", "planned"] as const;
// Opened on sight rather than on a click: a figure IS the result.
const IMAGE_EXTS = ["png", "jpg", "jpeg", "svg", "gif", "webp"];

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function kindWords(kind: string): { one: string; many: string; emoji: string; blurb: string } {
  const k = (C.kinds as Record<string, { one: string; many: string; emoji: string; blurb: string }>)[kind];
  return k ?? { one: kind, many: kind, emoji: "•", blurb: "" };
}

/** "1 batch", "3 samples" — the vocabulary carries both forms, so use them. */
function counted(kind: string, n: number): string {
  const words = kindWords(kind);
  return `${n} ${(n === 1 ? words.one : words.many).toLowerCase()}`;
}

function statusLabel(status: string | null | undefined): string {
  if (!status) return "";
  return (C.statuses as Record<string, string>)[status] ?? status;
}

function rowName(r: { label?: unknown; title?: unknown; path?: unknown; id?: unknown }): string {
  const text = (r.label ?? r.title ?? r.path ?? r.id ?? "") as string;
  if (text && r.path === text) return text.split("/").pop() || text;
  return String(text);
}

/** A record's `created` as a column: date and time, no seconds, no timezone
 *  theatre. The stored value is local-clock ISO without an offset, so it is
 *  cut rather than parsed — `new Date()` on it would re-read it as UTC on
 *  some browsers and shift every row by the offset. */
function createdCell(value: unknown): string {
  const text = String(value ?? "");
  if (!text) return "";
  const m = text.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/);
  return m ? `${m[1]} ${m[2]}` : text;
}

function fmtSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** The links cell: what this row points at, in words rather than ids. */
function linksCell(r: CampaignRecord): string {
  const bits: string[] = [];
  if (r.batch_id) bits.push(`batch ${r.batch_id}`);
  if (r.experiment_id) bits.push(`exp ${r.experiment_id}`);
  if (r.sample_ids?.length) bits.push(counted("sample", r.sample_ids.length));
  if (r.derived_from?.length) bits.push(`from ${r.derived_from.length}`);
  if (r.needs_review) bits.push("⚠ review");
  return bits.join(" · ");
}

/* ── status ─────────────────────────────────────────────────────── */

function Progress({ progress }: { progress: Record<string, number> }) {
  const entries = Object.entries(progress).filter(([, n]) => n > 0);
  if (!entries.length) return null;
  return (
    <span className="camp-progress">
      {entries.map(([status, n]) => (
        <span key={status} className={`camp-status camp-status-${status}`}>
          {n} {statusLabel(status)}
        </span>
      ))}
    </span>
  );
}

function StatusView({
  snap,
  questions,
  onOpenTray,
  onOpenKind,
  onOpenNotebook,
  onIdStyle,
}: {
  snap: CampaignSnapshot;
  questions: CampaignQuestions | null;
  onOpenTray: () => void;
  onOpenKind: (kind: CampaignKind) => void;
  onOpenNotebook: () => void;
  onIdStyle: (style: string) => void;
}) {
  const counts = snap.counts ?? ({} as Record<CampaignKind, number>);
  const open = snap.open_questions;
  return (
    <>
      <div className="camp-counts">
        {KINDS.map((kind) => {
          const words = kindWords(kind);
          const n = counts[kind] ?? 0;
          return (
            <button
              key={kind}
              className="camp-count"
              onClick={() => onOpenKind(kind)}
              title={words.blurb}
            >
              <span className="camp-count-n">{n}</span>
              <span className="camp-count-label">
                {words.emoji} {n === 1 ? words.one : words.many}
              </span>
              <Progress progress={snap.progress?.[kind]?.by_status ?? {}} />
            </button>
          );
        })}
      </div>

      <section className="tools-section">
        <h4>Waiting on you</h4>
        {!open || open.total === 0 ? (
          <p className="caption">{C.questions_empty}</p>
        ) : (
          <div className="camp-trays">
            {TRAYS.map((tray) => {
              const words = (C.trays as Record<string, { title: string; one: string; many: string; empty: string }>)[tray];
              const n = open[tray];
              const rows = questions?.[tray]?.rows ?? [];
              return (
                <div key={tray} className={`camp-tray${n ? "" : " camp-tray-clear"}`}>
                  <div className="camp-tray-head">
                    <strong>{words.title}</strong>
                    <span className="camp-tray-n">{n}</span>
                  </div>
                  {n === 0 ? (
                    <p className="caption">{words.empty}</p>
                  ) : (
                    <>
                      <ul className="camp-tray-rows">
                        {rows.slice(0, 4).map((r) => (
                          <li key={r.id} title={r.path ?? undefined}>
                            <code>{r.id}</code> {rowName(r)}
                            {r.note ? <span className="caption"> — {r.note}</span> : null}
                          </li>
                        ))}
                      </ul>
                      {n > Math.min(rows.length, 4) ? (
                        <button className="link-btn" onClick={onOpenTray}>
                          see all {n}
                        </button>
                      ) : null}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {(snap.recent_results ?? []).length > 0 && (
        <section className="tools-section">
          <h4>Most recent {kindWords("result").many.toLowerCase()}</h4>
          <ul className="camp-results">
            {(snap.recent_results ?? []).map((r) => (
              <li key={r.id}>
                <code>{r.id}</code>
                <span className="camp-chip">{r.kind}</span>
                <span className="camp-result-title" title={r.path ?? undefined}>
                  {r.title ?? r.path ?? r.id}
                </span>
                {r.n_sources > 0 ? (
                  <span className="caption">from {r.n_sources}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="tools-section">
        <h4>{C.notebook.title}</h4>
        <p className="caption">
          {snap.notebook?.exists
            ? `${snap.notebook.lines} line(s), last written ${snap.notebook.updated}`
            : C.notebook.empty}{" "}
          <button className="link-btn" onClick={onOpenNotebook}>
            {snap.notebook?.exists ? "Open it" : "Write one"}
          </button>
        </p>
        <div className="camp-folders">
          {Object.entries(snap.folders ?? {}).map(([key, folder]) => {
            const words = (C.folders as Record<string, { title: string; blurb: string }>)[key];
            return (
              <div key={key} className="camp-folder" title={folder.path}>
                <strong>{words?.title ?? key}</strong>
                <span className="caption">
                  {folder.files} file(s) in <code>{folder.name}/</code>
                </span>
                <span className="caption">{words?.blurb}</span>
              </div>
            );
          })}
        </div>
      </section>

      <section className="tools-section">
        <h4>{C.ids.title}</h4>
        <p className="caption">{C.ids.blurb}</p>
        <div className="camp-idstyle">
          <select
            value={snap.id_style ?? "random"}
            onChange={(e) => onIdStyle(e.target.value)}
            aria-label={C.ids.title}
          >
            {Object.entries(C.ids.styles).map(([key, style]) => (
              <option key={key} value={key}>
                {style.label}
              </option>
            ))}
          </select>
          <span className="caption">
            {(C.ids.styles as Record<string, { label: string; blurb: string }>)[
              snap.id_style ?? "random"
            ]?.blurb}
          </span>
        </div>
      </section>
    </>
  );
}

/* ── the trays, in full, actionable ─────────────────────────────── */

function TrayView({
  sessionId,
  questions,
  samples,
  onChanged,
  onOpenRecord,
}: {
  sessionId: string;
  questions: CampaignQuestions | null;
  samples: CampaignBrowse | null;
  onChanged: () => void;
  onOpenRecord: (id: string) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [target, setTarget] = useState<Record<string, string>>({});

  if (!questions) return <p className="caption">loading…</p>;
  if (questions.total === 0) return <p className="caption">{C.questions_empty}</p>;

  const place = async (recordId: string) => {
    const to = target[recordId];
    if (!to) return;
    setBusy(recordId);
    setError(null);
    try {
      await api.campaignLink(sessionId, recordId, to, "sample_ids");
      onChanged();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(null);
    }
  };

  const clearReview = async (recordId: string) => {
    setBusy(recordId);
    setError(null);
    try {
      // null removes the field, which is how the store clears a review
      // rather than leaving a `false` behind.
      await api.campaignRevise(sessionId, recordId, { needs_review: null });
      onChanged();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      {error ? <div className="error-banner">{error}</div> : null}
      {TRAYS.map((tray) => {
        const words = (C.trays as Record<string, { title: string; one: string; many: string; empty: string }>)[tray];
        const block = questions[tray];
        return (
          <section key={tray} className="tools-section">
            <h4>
              {words.title} <span className="camp-tray-n">{block.total}</span>
            </h4>
            {block.total === 0 ? (
              <p className="caption">{words.empty}</p>
            ) : (
              <ul className="camp-rows">
                {block.rows.map((r) => (
                  <li key={r.id} className="camp-row">
                    <button className="link-btn" onClick={() => onOpenRecord(r.id)}>
                      <code>{r.id}</code>
                    </button>
                    <span className="camp-row-name" title={r.path ?? undefined}>
                      {rowName(r)}
                    </span>
                    {r.note ? <span className="caption">{r.note}</span> : null}
                    {tray === "unplaced" ? (
                      <span className="camp-row-act">
                        <select
                          value={target[r.id] ?? ""}
                          onChange={(e) =>
                            setTarget((t) => ({ ...t, [r.id]: e.target.value }))
                          }
                        >
                          <option value="">place on sample…</option>
                          {(samples?.rows ?? []).map((s) => (
                            <option key={s.id} value={s.id}>
                              {rowName(s)} ({s.id})
                            </option>
                          ))}
                        </select>
                        <button
                          disabled={!target[r.id] || busy === r.id}
                          onClick={() => void place(r.id)}
                        >
                          {busy === r.id ? "…" : "place"}
                        </button>
                      </span>
                    ) : null}
                    {tray === "needs_review" ? (
                      <button
                        className="camp-row-act"
                        disabled={busy === r.id}
                        onClick={() => void clearReview(r.id)}
                      >
                        {busy === r.id ? "…" : "looks right"}
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {block.total > block.rows.length ? (
              <p className="caption">
                showing {block.rows.length} of {block.total}
              </p>
            ) : null}
          </section>
        );
      })}
      {(samples?.total ?? 0) > (samples?.rows.length ?? 0) ? (
        <p className="caption">
          The sample list offers the first {samples?.rows.length} of {samples?.total};
          use the campaign CLI or the browser for one further down.
        </p>
      ) : null}
    </>
  );
}

/* ── the record browser ─────────────────────────────────────────── */

function BrowseView({
  sessionId,
  kind,
  onKind,
  onOpenRecord,
  offset,
  setOffset,
}: {
  sessionId: string;
  kind: CampaignKind;
  onKind: (k: CampaignKind) => void;
  onOpenRecord: (id: string) => void;
  // Held by the panel, not here: opening a record unmounts this view, and
  // "Back" has to return to the page you left rather than to the first one.
  offset: number;
  setOffset: (n: number) => void;
}) {
  const [page, setPage] = useState<CampaignBrowse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const LIMIT = 50;

  useEffect(() => {
    let alive = true;
    api
      .campaignBrowse(sessionId, kind, LIMIT, offset)
      .then((p) => alive && (setPage(p), setError(null)))
      .catch((e) => alive && setError(errText(e)));
    return () => {
      alive = false;
    };
  }, [sessionId, kind, offset]);

  const words = kindWords(kind);
  // Which columns this kind HAS is a schema fact, so the view decides it:
  // `kind` is declared on a datafile and a result only, and showing it for
  // every kind left an empty column that read as missing data.
  const columns = page?.display_columns ?? ["id", "name", "created", "links"];
  return (
    <>
      <div className="camp-kindbar">
        {KINDS.map((k) => (
          <button
            key={k}
            className={k === kind ? "active" : ""}
            onClick={() => onKind(k)}
          >
            {kindWords(k).emoji} {kindWords(k).many}
          </button>
        ))}
      </div>
      <p className="caption">{words.blurb}</p>
      {error ? <div className="error-banner">{error}</div> : null}
      {!page ? (
        <p className="caption">loading…</p>
      ) : (
        <>
          <div className="table-scroll">
            <table className="data-table camp-browse-table">
              <thead>
                <tr>
                  {columns.map((c) => (
                    <th key={c} className={`camp-col-${c}`}>
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((r) => (
                  <tr key={r.id}>
                    {columns.map((c) => (
                      <td
                        key={c}
                        className={
                          c === "links"
                            ? "caption"
                            : c === "name"
                              ? "camp-cell-name"
                              : undefined
                        }
                        // A result's title is a sentence; clipped in the cell
                        // with the whole of it on hover, so the columns after
                        // it stay on screen.
                        title={c === "name" ? rowName(r) : undefined}
                      >
                        {c === "id" ? (
                          <button className="link-btn" onClick={() => onOpenRecord(r.id)}>
                            <code>{r.id}</code>
                          </button>
                        ) : c === "name" ? (
                          rowName(r)
                        ) : c === "created" ? (
                          createdCell(r.created)
                        ) : c === "status" ? (
                          statusLabel(r.status)
                        ) : c === "links" ? (
                          linksCell(r)
                        ) : (
                          ((r[c] as string) ?? "")
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="camp-pager">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>
              ← previous
            </button>
            <span className="caption">
              {page.total === 0
                ? "none"
                : `${page.offset + 1}–${page.offset + page.rows.length} of ${page.total}`}
            </span>
            <button
              disabled={page.offset + page.rows.length >= page.total}
              onClick={() => setOffset(offset + LIMIT)}
            >
              next →
            </button>
          </div>
        </>
      )}
    </>
  );
}

/* ── the file a record points at ─────────────────────────────────── */

/** The display pane: a result's figure, table, report or script, shown here
 *  rather than left as a path to go and find.
 *
 * The rendering is `PreviewBody` from the Files tab — images, csv/tsv/xlsx
 * tables, markdown, json, code, npy arrays and structures — so a format the
 * Files tab can show, this shows, and neither drifts from the other. All it
 * adds is the campaign's own question: does the file this record names still
 * exist, and is it inside the session we are allowed to serve from.
 *
 * Collapsed for anything but a figure. A result row is usually opened to
 * read its lineage, and a 1,091-row table unrolling above the fields is
 * worse than a click. */
function RecordFile({ sessionId, recordId }: { sessionId: string; recordId: string }) {
  const [file, setFile] = useState<CampaignFile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    setFile(null);
    setOpen(false);
    api
      .campaignRecordFile(sessionId, recordId)
      .then((f) => {
        if (!alive) return;
        setFile(f);
        setError(null);
        // A figure is the thing itself; everything else is opened on ask.
        setOpen(f.served && IMAGE_EXTS.includes(f.ext));
      })
      .catch((e) => alive && setError(errText(e)));
    return () => {
      alive = false;
    };
  }, [sessionId, recordId]);

  if (error) return <p className="caption warn">{error}</p>;
  if (!file) return null;

  const why =
    file.reason === "no_path"
      ? C.record.no_path
      : file.reason === "missing"
        ? C.record.missing
        : file.reason === "outside"
          ? C.record.outside
          : null;

  return (
    <div className="camp-file">
      <div className="camp-file-head">
        <strong>{file.name}</strong>
        <span className="caption">
          {file.exists ? fmtSize(file.size) : "not on disk"}
          {file.ext ? ` · .${file.ext}` : ""}
        </span>
        {file.served ? (
          <span className="card-actions">
            <button onClick={() => setOpen(!open)}>
              {open ? "Hide" : C.record.preview}
            </button>
            <a href={api.fileUrl(sessionId, file.rel ?? "")} download={file.name}>
              <button>Download</button>
            </a>
          </span>
        ) : null}
      </div>
      {why ? <p className="caption">{why}</p> : null}
      {open && file.served && file.rel ? (
        <div className="camp-file-body">
          <PreviewBody
            sessionId={sessionId}
            path={file.rel}
            e={file.ext}
            url={api.fileUrl(sessionId, file.rel)}
          />
        </div>
      ) : null}
    </div>
  );
}

/* ── one record ─────────────────────────────────────────────────── */

function RecordView({
  sessionId,
  recordId,
  onClose,
  onOpenRecord,
}: {
  sessionId: string;
  recordId: string;
  onClose: () => void;
  onOpenRecord: (id: string) => void;
}) {
  const [view, setView] = useState<CampaignRecordView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setView(null);
    api
      .campaignRecord(sessionId, recordId)
      .then((v) => alive && (setView(v), setError(null)))
      .catch((e) => alive && setError(errText(e)));
    return () => {
      alive = false;
    };
  }, [sessionId, recordId]);

  if (error) return <div className="error-banner">{error}</div>;
  if (!view) return <p className="caption">loading…</p>;

  const words = kindWords(view.kind);
  const fields = Object.entries(view.record).filter(
    ([k, v]) =>
      !k.startsWith("_") &&
      v !== null &&
      v !== "" &&
      !(Array.isArray(v) && v.length === 0),
  );
  return (
    <section className="tools-section camp-record">
      {/* Above the name, not beside it: this is a page you came to from a
          list, so leaving it is the first control, not an afterthought. */}
      <div className="camp-back">
        <button onClick={onClose}>← {C.record.back}</button>
      </div>
      <h4>
        {words.emoji} {words.one} <code>{view.record.id}</code>
      </h4>
      {view.record.path ? <RecordFile sessionId={sessionId} recordId={recordId} /> : null}
      <dl className="camp-fields">
        {fields.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{Array.isArray(v) ? v.join(", ") : String(v)}</dd>
          </div>
        ))}
      </dl>
      {Object.entries(view.related).map(([name, related]) => {
        const rows = Array.isArray(related) ? related : related ? [related] : [];
        if (!rows.length) return null;
        return (
          <div key={name} className="camp-related">
            <strong>
              {name.replace(/_/g, " ")} <span className="camp-tray-n">{rows.length}</span>
            </strong>
            <ul>
              {rows.slice(0, 20).map((r) => (
                <li key={String(r.id)}>
                  <button className="link-btn" onClick={() => onOpenRecord(String(r.id))}>
                    <code>{r.id}</code>
                  </button>{" "}
                  {rowName(r)}
                </li>
              ))}
            </ul>
            {rows.length > 20 ? (
              <p className="caption">… {rows.length - 20} more</p>
            ) : null}
          </div>
        );
      })}
    </section>
  );
}

/* ── the query box ──────────────────────────────────────────────── */

function QueryView({ sessionId }: { sessionId: string }) {
  const [tables, setTables] = useState<CampaignTables | null>(null);
  // Typed as string, not the literal: VOCAB is `as const`.
  const [sql, setSql] = useState<string>(C.query.placeholder);
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null);
  const [columns, setColumns] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.campaignTables(sessionId).then(setTables).catch(() => setTables(null));
  }, [sessionId]);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.campaignQuery(sessionId, sql);
      setRows(r.rows);
      setColumns(r.columns);
    } catch (e) {
      setError(errText(e));
      setRows(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="tools-section">
      <h4>{C.query.title}</h4>
      <p className="caption">{C.query.blurb}</p>
      {tables && !tables.available ? (
        <p className="caption warn">{C.query.unavailable}</p>
      ) : null}
      <textarea
        className="camp-sql"
        rows={3}
        value={sql}
        onChange={(e) => setSql(e.target.value)}
        spellCheck={false}
      />
      <div className="card-actions">
        <button disabled={busy} onClick={() => void run()}>
          {busy ? "running…" : "Run"}
        </button>
      </div>
      {error ? <div className="error-banner">{error}</div> : null}
      {rows ? (
        rows.length === 0 ? (
          <p className="caption">{C.query.no_rows}</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  {columns.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    {columns.map((c) => (
                      <td key={c}>{r[c] === null ? "" : String(r[c])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : null}
      {tables?.available ? (
        <details className="camp-schema">
          <summary className="caption">tables and columns</summary>
          {Object.entries(tables.tables).map(([name, cols]) => (
            <p key={name} className="caption">
              <code>{name}</code> — {cols.join(", ")}
            </p>
          ))}
        </details>
      ) : null}
    </section>
  );
}

/* ── the panel ──────────────────────────────────────────────────── */

type View = "status" | "trays" | "browse" | "notebook" | "query";

export function CampaignPanel({
  sessionId,
  active,
  filesVersion,
}: {
  sessionId: string;
  active: boolean;
  filesVersion?: number;
}) {
  const [snap, setSnap] = useState<CampaignSnapshot | null>(null);
  const [questions, setQuestions] = useState<CampaignQuestions | null>(null);
  const [samples, setSamples] = useState<CampaignBrowse | null>(null);
  const [notebook, setNotebook] = useState<CampaignNotebook | null>(null);
  const [view, setView] = useState<View>("status");
  const [kind, setKind] = useState<CampaignKind>("sample");
  const [offset, setOffset] = useState(0);
  const [openRecord, setOpenRecord] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The ingest notice, and whether it is still an OFFER. A notice that has
  // already written must not keep offering to write: the first browser run
  // left "write these records" under "Wrote 1 batch, 3 samples…".
  const [ingest, setIngest] = useState<{ text: string; offer: boolean } | null>(null);

  const refresh = useCallback(async () => {
    try {
      const s = await api.campaign(sessionId);
      setSnap(s);
      setError(null);
      if (!s.has_campaign) {
        setQuestions(null);
        return;
      }
      const [q, smp] = await Promise.all([
        api.campaignQuestions(sessionId).catch(() => null),
        // The place-on-sample picker needs sample ids; one page is enough to
        // place a file, and the note under the tray says so.
        api.campaignBrowse(sessionId, "sample", 200, 0).catch(() => null),
      ]);
      setQuestions(q);
      setSamples(smp);
    } catch (e) {
      setError(errText(e));
    }
  }, [sessionId]);

  // The agents write to the campaign as they work (adoption on every
  // run_task, planned rows at plan approval), so the panel re-reads when
  // the session's files change as well as when it is opened.
  useEffect(() => {
    if (active) void refresh();
  }, [active, filesVersion, refresh]);

  useEffect(() => {
    if (!active || view !== "notebook" || notebook) return;
    api.campaignNotebook(sessionId).then(setNotebook).catch((e) => setError(errText(e)));
  }, [active, view, notebook, sessionId]);

  const runIngest = async (apply: boolean) => {
    setBusy(true);
    setIngest(null);
    try {
      const r = await api.campaignIngest(sessionId, { apply });
      if ("written" in r && r.written) {
        const wrote = Object.entries(r.written)
          .filter(([k, n]) => n > 0 && k !== "skipped")
          .map(([k, n]) => counted(k, n));
        // The preview counts the files in the inbox; this counts what was
        // NEW. Say how many were already there, or the two numbers disagree
        // for no visible reason on a second run.
        const skipped = r.written.skipped ?? 0;
        const already = skipped ? ` ${skipped} already registered.` : "";
        setIngest({
          text: wrote.length
            ? `Wrote ${wrote.join(", ")}.${already}`
            : `Nothing new —${already || " nothing to write."}`,
          offer: false,
        });
      } else {
        const plan = "plan" in r ? r.plan : r;
        setIngest({
          text: plan.blocked
            ? plan.block_question ?? "Ingest is blocked."
            : `${counted("datafile", plan.summary.data)} in ${plan.source}: ` +
                Object.entries(plan.summary.by_evidence)
                  .map(([k, n]) => `${n} ${k}`)
                  .join(", "),
          // A blocked plan has a question to answer, not records to write.
          offer: !plan.blocked && plan.summary.data > 0,
        });
      }
      await refresh();
    } catch (e) {
      setIngest({ text: errText(e), offer: false });
    } finally {
      setBusy(false);
    }
  };

  if (error) {
    return (
      <div className="skills-panel">
        <section className="tools-section">
          <h3>{C.name}</h3>
          <p className="caption warn">{error}</p>
        </section>
      </div>
    );
  }
  if (!snap) {
    return (
      <div className="skills-panel">
        <p className="caption">loading…</p>
      </div>
    );
  }

  if (!snap.has_campaign) {
    return (
      <div className="skills-panel camp-panel">
        <section className="tools-section">
          <h3>
            {C.emoji} {C.name}
          </h3>
          <p className="caption">{snap.message ?? C.no_campaign}</p>
          <p className="caption">
            A session started before the campaign layer has none. Creating one
            here is additive — nothing already in <code>{snap.session_dir}</code>{" "}
            moves — and <code>scilink campaign adopt --apply</code> can then
            register what the agents have already produced.
          </p>
          <div className="card-actions">
            <button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setSnap(await api.campaignCreate(sessionId, {}));
                  await refresh();
                } catch (e) {
                  setError(errText(e));
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "creating…" : "Create a campaign here"}
            </button>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="skills-panel camp-panel">
      <section className="tools-section">
        <h3>
          {C.emoji} {snap.title}
        </h3>
        <p className="caption">
          <code>{snap.id}</code> · {statusLabel(snap.status) || snap.status} ·{" "}
          {snap.objective || C.blurb}
        </p>
        <div className="camp-views">
          {(["status", "trays", "browse", "notebook", "query"] as View[]).map((v) => (
            <button
              key={v}
              className={view === v ? "active" : ""}
              onClick={() => {
                setView(v);
                setOpenRecord(null);
              }}
            >
              {/* Every label is the vocabulary's; the tray is the only one
                  that carries a number, and that is the surface's. */}
              {C.views[v]}
              {v === "trays" && snap.open_questions?.total
                ? ` (${snap.open_questions.total})`
                : ""}
            </button>
          ))}
          <button
            className="camp-ingest"
            disabled={busy}
            title={`Read ${snap.folders?.inbox?.name ?? "notebook"}/ and propose where its files belong`}
            onClick={() => void runIngest(false)}
          >
            {busy ? "reading…" : "Read the inbox"}
          </button>
        </div>
        {ingest ? (
          <p className="caption">
            {ingest.text}
            {ingest.offer ? (
              <>
                {" "}
                <button className="link-btn" disabled={busy} onClick={() => void runIngest(true)}>
                  write these records
                </button>
              </>
            ) : null}
          </p>
        ) : null}
      </section>

      {openRecord ? (
        <RecordView
          sessionId={sessionId}
          recordId={openRecord}
          onClose={() => setOpenRecord(null)}
          onOpenRecord={setOpenRecord}
        />
      ) : view === "status" ? (
        <StatusView
          snap={snap}
          questions={questions}
          onOpenTray={() => setView("trays")}
          onOpenKind={(k) => {
            setKind(k);
            setView("browse");
          }}
          onOpenNotebook={() => setView("notebook")}
          onIdStyle={async (id_style) => {
            try {
              setSnap(await api.campaignSetMeta(sessionId, { id_style }));
            } catch (e) {
              setError(errText(e));
            }
          }}
        />
      ) : view === "trays" ? (
        <TrayView
          sessionId={sessionId}
          questions={questions}
          samples={samples}
          onChanged={() => void refresh()}
          onOpenRecord={setOpenRecord}
        />
      ) : view === "browse" ? (
        <BrowseView
          sessionId={sessionId}
          kind={kind}
          onKind={(k) => {
            setKind(k);
            setOffset(0);
          }}
          onOpenRecord={setOpenRecord}
          offset={offset}
          setOffset={setOffset}
        />
      ) : view === "notebook" ? (
        <NotebookPanel
          sessionId={sessionId}
          notebook={notebook}
          onSaved={(n) => {
            setNotebook(n);
            void refresh();
          }}
        />
      ) : (
        <QueryView sessionId={sessionId} />
      )}
    </div>
  );
}
