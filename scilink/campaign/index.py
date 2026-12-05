"""``campaign.sqlite`` — a disposable projection of ``campaign.json``.

The index exists so the joins a person actually asks for are one query
("which samples of the Nd batch have data but no analysis") instead of a walk
over nested lists. It is **derived**: delete it and it rebuilds from the
document. Nothing writes to it except ``build``, and nothing reads the
document through it — the document stays the source of truth.

Two rules follow from that:

- **Staleness is detected, not assumed.** The index records the document's
  mtime and size; ``connect`` rebuilds when they differ, so a hand-edit to
  ``campaign.json`` is picked up without anyone remembering to refresh.
- **Queries are read-only.** ``query`` refuses anything but a single SELECT.
  The agent-facing surface is a query tool, and a tool that can also write is
  a tool that will eventually write by accident.

Multi-valued reference fields (``sample_ids``, ``derived_from``) become link
tables, which is what makes them joinable at all.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import schema
from .store import Campaign

INDEX_FILE = "campaign.sqlite"

_SELECT_ONLY = re.compile(r"^\s*(?:with\b.*?)?\s*select\b", re.IGNORECASE | re.DOTALL)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|replace)\b",
    re.IGNORECASE)


class QueryRefused(ValueError):
    """The query is not a single read."""


def index_path(root: Any) -> Path:
    return Path(root).expanduser().resolve() / INDEX_FILE


def _columns(kind: str) -> Tuple[str, ...]:
    """Scalar and JSON-text columns for ``kind`` — the multi-id fields become
    link tables instead."""
    return tuple(name for name, _t, _r in schema.FIELDS[kind] if name not in schema.MULTI)


def _schema_sql() -> List[str]:
    stmts: List[str] = []
    for kind in schema.KINDS:
        cols = ", ".join(f'"{c}"' for c in _columns(kind))
        stmts.append(f'CREATE TABLE "{schema.TABLE[kind]}" ({cols}, '
                     f'PRIMARY KEY ("id"))')
    # One link table per multi-valued field, named <table>_<field>.
    for kind, refs in schema.REFERENCES.items():
        for field in refs:
            if field in schema.MULTI:
                stmts.append(f'CREATE TABLE "{_link_table(kind, field)}" '
                             f'("{kind}_id" TEXT, "ref_id" TEXT)')
    stmts.append('CREATE TABLE "_meta" ("key" TEXT PRIMARY KEY, "value" TEXT)')
    return stmts


def _link_table(kind: str, field: str) -> str:
    return f"{schema.TABLE[kind]}_{field}"


def link_tables() -> Dict[str, Tuple[str, str]]:
    """``{table name: (kind, field)}`` for the link tables, for callers that
    want to know what is joinable without reading the SQL."""
    return {_link_table(k, f): (k, f) for k, refs in schema.REFERENCES.items()
            for f in refs if f in schema.MULTI}


def build(campaign: Campaign, *, path: Optional[Path] = None) -> Path:
    """(Re)build the index from the document. Returns the index path."""
    doc = campaign.document()
    target = Path(path) if path else index_path(campaign.root)
    tmp = target.with_suffix(".sqlite.building")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(str(tmp))
    try:
        with conn:
            for stmt in _schema_sql():
                conn.execute(stmt)
            for kind in schema.KINDS:
                cols = _columns(kind)
                rows = doc.get(schema.TABLE[kind]) or []
                col_list = ", ".join('"%s"' % c for c in cols)
                placeholders = ", ".join("?" * len(cols))
                conn.executemany(
                    f'INSERT INTO "{schema.TABLE[kind]}" ({col_list}) '
                    f'VALUES ({placeholders})',
                    [tuple(_cell(r.get(c)) for c in cols) for r in rows])
                for field in schema.REFERENCES.get(kind, {}):
                    if field not in schema.MULTI:
                        continue
                    conn.executemany(
                        f'INSERT INTO "{_link_table(kind, field)}" VALUES (?, ?)',
                        [(r.get("id"), ref) for r in rows
                         for ref in (r.get(field) or [])])
            conn.executemany('INSERT INTO "_meta" VALUES (?, ?)',
                             list(_stamp(campaign).items()))
    finally:
        conn.close()
    tmp.replace(target)
    return target


def connect(campaign: Campaign, *, rebuild: bool = False) -> sqlite3.Connection:
    """A read-only connection to a fresh index, rebuilding when stale."""
    target = index_path(campaign.root)
    if rebuild or not target.is_file() or _stale(campaign, target):
        try:
            build(campaign, path=target)
        except (OSError, sqlite3.OperationalError):
            # The campaign directory cannot be written to — a campaign on a
            # read-only mount, or one another user owns. The index is
            # derived, so build a throwaway copy instead of failing the read.
            # Where a shared cache should live is open (see the proposal);
            # until then the cost is a rebuild per process.
            target = _fallback_path(campaign)
            build(campaign, path=target)
    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _fallback_path(campaign: Campaign) -> Path:
    """An index location outside the campaign, keyed to its path."""
    import hashlib
    import tempfile
    key = hashlib.sha256(str(campaign.path).encode("utf-8")).hexdigest()[:16]
    base = Path(tempfile.gettempdir()) / "scilink-campaign-index"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{key}.sqlite"


def query(campaign: Campaign, sql: str,
          params: Optional[Any] = None, *, limit: int = 500) -> List[Dict[str, Any]]:
    """Run one SELECT against the index and return rows as dicts.

    ``limit`` caps what comes back, because this is what an agent tool calls
    and an unbounded result is how a query becomes a context problem.
    """
    if not _SELECT_ONLY.match(sql or "") or _FORBIDDEN.search(sql or ""):
        raise QueryRefused(
            "Only a single SELECT (optionally with a WITH clause) can be run "
            "against the campaign index. The index is derived; to change the "
            "campaign, write to campaign.json through the store.")
    if ";" in sql.rstrip().rstrip(";"):
        raise QueryRefused("One statement at a time.")
    conn = connect(campaign)
    try:
        cur = conn.execute(sql, params or ())
        return [dict(row) for row in cur.fetchmany(limit)]
    finally:
        conn.close()


def tables(campaign: Campaign) -> Dict[str, List[str]]:
    """``{table: [column, ...]}`` — what a query may refer to."""
    conn = connect(campaign)
    try:
        out: Dict[str, List[str]] = {}
        for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE '\\_%' ESCAPE '\\' ORDER BY name"):
            out[name] = [r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')]
        return out
    finally:
        conn.close()


def _cell(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, bool):
        return int(value)
    return value


def _projection() -> str:
    """A fingerprint of the columns this code projects.

    The index is a projection of ``schema.FIELDS``, so adding a field to a
    record kind makes an existing index wrong in a way the document's mtime
    cannot show: the document never changed, but a query for the new column
    would fail against the old file. Fingerprinting the layout makes a schema
    change invalidate the index exactly like a document change does.
    """
    import hashlib
    layout = ";".join(f"{schema.TABLE[k]}:{','.join(_columns(k))}"
                      for k in schema.KINDS)
    return hashlib.sha256(layout.encode("utf-8")).hexdigest()[:12]


def _stamp(campaign: Campaign) -> Dict[str, str]:
    st = campaign.path.stat()
    return {"source": str(campaign.path), "mtime_ns": str(st.st_mtime_ns),
            "size": str(st.st_size), "schema_version": "1",
            "projection": _projection()}


def _stale(campaign: Campaign, target: Path) -> bool:
    """Whether the index was built from a different document — or by different
    code — than what is here now. A hand-edit changes mtime and almost always
    size; comparing both is cheap and catches an editor that preserves one of
    them. The projection fingerprint catches a schema change under a document
    that did not move."""
    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    except sqlite3.Error:
        return True
    try:
        have = {k: v for k, v in conn.execute('SELECT "key", "value" FROM "_meta"')}
    except sqlite3.Error:
        return True                     # not our index, or truncated
    finally:
        conn.close()
    try:
        want = _stamp(campaign)
    except OSError:
        return True
    return any(have.get(k) != want[k]
               for k in ("mtime_ns", "size", "schema_version", "projection"))
