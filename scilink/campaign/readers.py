"""What is inside a data file, read by a per-format reader.

A filename is a hint a human typed. The data usually *declares* its own
samples, and that is the evidence worth linking on: a plate reader's export
carries the plate, the well coordinates and a name per well; a delimited table
usually names its wells or samples in a header. So ingest asks a reader first
and falls back to the filename, never the other way round.

Readers are pluggable on purpose::

    from scilink.campaign import readers

    @readers.register(".mydata", name="my instrument")
    def read_mydata(path):
        return readers.Manifest(
            container="plate 3",
            entries=[readers.Entry(label="A1", position="A1")],
            detail={"instrument": "MyReader 9000"})

Registering a reader for a suffix turns every later file of that format into
content evidence, which is how the instrument-schema work outside this
project lands here: what a reader needs to know is where the sample identity,
the well or channel index and the acquisition time live, and that is exactly
what the ingest agent asks for when no reader claims a suffix.

A reader returns a ``Manifest`` or ``None``. It must not raise on a file it
cannot make sense of — ``probe`` turns a failure into "no evidence", because
one odd file should never fail a whole ingest.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

_logger = logging.getLogger(__name__)

#: Row letters for a plate position. 26 rows covers every plate in use.
_ROWS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


@dataclass
class Entry:
    """One thing inside a file that could be a sample."""
    label: str
    position: Optional[str] = None          # "A1" for a plate well
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Manifest:
    """What a reader found: the container (a plate, a run) and its entries."""
    container: Optional[str] = None
    entries: List[Entry] = field(default_factory=list)
    detail: Dict[str, Any] = field(default_factory=dict)
    reader: str = ""

    def __bool__(self) -> bool:
        return bool(self.entries or self.container)


Reader = Callable[[Path], Optional[Manifest]]

_READERS: Dict[str, List[tuple]] = {}


def register(*suffixes: str, name: str = "") -> Callable[[Reader], Reader]:
    """Register a reader for one or more suffixes. Last registered wins."""
    def decorate(fn: Reader) -> Reader:
        for suffix in suffixes:
            _READERS.setdefault(suffix.lower(), []).append((name or fn.__name__, fn))
        return fn
    return decorate


def known_suffixes() -> List[str]:
    return sorted(_READERS)


def has_reader(path: Any) -> bool:
    return Path(path).suffix.lower() in _READERS


def probe(path: Any) -> Optional[Manifest]:
    """Ask the readers for this suffix, most recently registered first.

    Returns ``None`` when no reader claims the format or none could make
    sense of the file. Never raises: a reader that breaks on one file
    contributes no evidence rather than failing the ingest.
    """
    p = Path(path)
    for name, fn in reversed(_READERS.get(p.suffix.lower(), [])):
        try:
            manifest = fn(p)
        except Exception as exc:            # a reader is third-party by design
            _logger.debug(f"reader {name} could not read {p.name}: {exc}")
            continue
        if manifest:
            manifest.reader = manifest.reader or name
            return manifest
    return None


def well_name(x: Any, y: Any) -> Optional[str]:
    """``A1`` from a zero-based row/column pair.

    SkanIt writes ``WellLocationX`` as the row and ``WellLocationY`` as the
    column, both zero-based; a 96-well plate is 8 rows by 12 columns.
    """
    try:
        row, col = int(x), int(y)
    except (TypeError, ValueError):
        return None
    if not (0 <= row < len(_ROWS)) or col < 0:
        return None
    return f"{_ROWS[row]}{col + 1}"


# ── SkanIt (.skax) ────────────────────────────────────────────────────────

# .skax is a zip of .NET DataContract XML. Shared objects are written once
# with a z:Id and referenced afterwards as z:Ref, so a naive walk sees empty
# elements where the interesting content is: the <Sample> under a <Replicate>
# is a z:Ref back to the <ReplicateContent> that holds the name. Resolving
# those is the difference between 96 wells of data and 96 wells of nothing.
_Z = "{http://schemas.microsoft.com/2003/10/Serialization/}"
_SKAX_MEMBERS = ("Session.xml", "Header.xml")


@register(".skax", name="skanit")
def read_skax(path: Path) -> Optional[Manifest]:
    """Plate, wells and per-well sample from a SkanIt session export."""
    import xml.etree.ElementTree as ET

    if not zipfile.is_zipfile(path):
        return None
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "Session.xml" not in names:
            return None
        session = ET.fromstring(z.read("Session.xml"))
        header = (ET.fromstring(z.read("Header.xml"))
                  if "Header.xml" in names else None)

    by_id: Dict[str, ET.Element] = {}
    for el in session.iter():
        zid = el.get(f"{_Z}Id")
        if zid:
            by_id[zid] = el

    def resolve(el: Optional[ET.Element]) -> Optional[ET.Element]:
        """Follow a z:Ref to the element that actually holds the content."""
        seen = set()
        while el is not None:
            ref = el.get(f"{_Z}Ref")
            if not ref or ref in seen:
                return el
            seen.add(ref)
            el = by_id.get(ref)
        return None

    def child_text(el: ET.Element, tag: str) -> str:
        for c in el:
            if _local(c.tag) == tag:
                got = resolve(c)
                return (got.text or "").strip() if got is not None else ""
        return ""

    plate_name, entries = None, []
    for el in session.iter():
        tag = _local(el.tag)
        if tag == "Plate" and plate_name is None:
            plate_name = child_text(el, "Name") or None
        if tag != "Well":
            continue
        position = well_name(child_text(el, "WellLocationX"),
                             child_text(el, "WellLocationY"))
        content = _skax_well_content(el, resolve)
        label = (content.get("Name") or "").strip() or position
        if not label:
            continue
        # A plate is routinely part-loaded: the measured 96-well export had
        # content in 56 wells and nothing in the other 40. An empty well is
        # reported and marked, never minted as a sample.
        entry_detail = {k: v for k, v in content.items() if k != "Name" and v}
        if not content:
            entry_detail["empty"] = True
        entries.append(Entry(label=label, position=position, detail=entry_detail))

    if not entries and not plate_name:
        return None
    loaded = [e for e in entries if not e.detail.get("empty")]
    detail: Dict[str, Any] = {"wells": len(entries), "loaded": len(loaded),
                              "empty": len(entries) - len(loaded)}
    if header is not None:
        original = _first_text(header, "OriginalLoadPath")
        if original:
            detail["original_path"] = original
    # SkanIt names unknowns Un0001, Un0002, ... — a default, not a decision,
    # so the names carry no sample identity and the well position is what does.
    if loaded and all(re.fullmatch(r"Un\d+", e.label or "") for e in loaded):
        detail["labels_are_instrument_defaults"] = True
    return Manifest(container=plate_name, entries=entries, detail=detail)


def _skax_well_content(well: Any, resolve) -> Dict[str, str]:
    """The sample fields of a well, through Replicate -> Contents -> content."""
    out: Dict[str, str] = {}
    for replicate in (resolve(c) for c in well if _local(c.tag) == "Replicate"):
        if replicate is None:
            continue
        for contents in (c for c in replicate if _local(c.tag) == "Contents"):
            for raw in contents:
                content = resolve(raw)
                if content is None:
                    continue
                for leaf in content:
                    tag = _local(leaf.tag)
                    if tag in ("Name", "SampleType", "Concentration",
                               "Dilution", "Unit"):
                        got = resolve(leaf)
                        text = (got.text or "").strip() if got is not None else ""
                        out.setdefault(tag, text)
                    elif tag == "Groups":
                        for group in leaf:
                            g = resolve(group)
                            if g is not None:
                                out.setdefault("Group", _first_text(g, "Name"))
                if out:
                    return out
    return out


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _first_text(el: Any, tag: str) -> str:
    for node in el.iter():
        if _local(node.tag) == tag:
            return (node.text or "").strip()
    return ""


# ── delimited tables (.csv, .tsv, .txt) ───────────────────────────────────

#: Header names that identify the thing a row is about.
_LABEL_COLUMNS = ("sample", "sample_id", "sample id", "sample name", "name",
                  "id", "label", "specimen")
_POSITION_COLUMNS = ("well", "well_id", "well id", "position", "wellposition",
                     "well position", "cell")
_MAX_ROWS = 4000


@register(".csv", ".tsv", name="delimited")
def read_delimited(path: Path) -> Optional[Manifest]:
    """Sample or well names from a table's header and rows."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    if not text.strip():
        return None
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel if path.suffix.lower() == ".csv" else csv.excel_tab

    rows = list(csv.reader(io.StringIO(text), dialect))
    if len(rows) < 2:
        return None
    header = [(c or "").strip() for c in rows[0]]
    lower = [c.lower() for c in header]
    label_at = _column_index(lower, _LABEL_COLUMNS)
    position_at = _column_index(lower, _POSITION_COLUMNS)
    if label_at is None and position_at is None:
        return None

    entries, seen = [], set()
    for row in rows[1:_MAX_ROWS + 1]:
        label = _cell(row, label_at)
        position = _cell(row, position_at)
        key = (label or position or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        entries.append(Entry(label=label or position, position=position or None))
    if not entries:
        return None
    return Manifest(entries=entries,
                    detail={"columns": header[:24], "rows": len(rows) - 1})


def _column_index(lower_header: Sequence[str], candidates: Sequence[str]):
    for want in candidates:
        if want in lower_header:
            return lower_header.index(want)
    # A header that merely contains the word ("Well Position", "Sample Name")
    for i, name in enumerate(lower_header):
        if any(re.search(rf"\b{re.escape(w)}\b", name) for w in candidates):
            return i
    return None


def _cell(row: Sequence[str], at: Optional[int]) -> str:
    if at is None or at >= len(row):
        return ""
    return (row[at] or "").strip()
