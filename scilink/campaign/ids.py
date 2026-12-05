"""Identifiers a person can read off a vial and type into a notebook.

Two kinds, for two different jobs:

- A **campaign id** is written by a human and says what the campaign is
  (``CdSeNPs_ElectrodeFabrication_122526``). It is checked, not invented:
  ``as_campaign_id`` only folds a name that already exists (a session
  folder's) onto the alphabet, for the campaign nobody asked to create.
- A **record id** (batch, sample, experiment, datafile, result) is minted by
  the system. Nobody propagates a hundred of these by hand, so the human's own
  loose name lives on ``label`` and identity lives here.

Record ids are 8 characters of Crockford base32 — digits plus consonant-heavy
letters with ``I``, ``L``, ``O`` and ``U`` left out, so the ``0``/``O`` and
``1``/``l`` pairs that ruin a hand-copied id cannot occur. That is
32**8 ~ 1.1e12 per kind, and minting is checked against the records that exist
rather than argued probabilistically: ``mint`` redraws on a collision.

Two things shape an id beyond the draw, and both exist because these are read
off a vial and typed into a notebook:

- **A kind letter.** A batch id starts with ``B`` and a sample id with ``S``,
  so the two a person handles physically are told apart at a glance and a
  sample id pasted into a batch field looks wrong immediately. Both letters
  are in the alphabet, so a prefixed id is an ordinary record id — nothing
  validates differently, and the ids minted before this stay valid.
- **A style.** ``random`` is the original: eight characters with no
  resemblance to anything. ``reflect`` spends up to four of them on the
  record's own label (``A1`` -> ``SA1…``), which is what makes a folder of
  per-sample files skimmable. The campaign chooses one (``id_style`` in the
  document) rather than the caller, because ids that change shape halfway
  through a campaign are worse than either choice.

``reflect`` trades randomness for legibility — three random characters is
32**3 per label stem, not 32**8 — so minting walks progressively shorter
stems and ends at a pure random draw. Uniqueness is still checked against
the campaign, never argued.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Container, Optional

# Crockford base32 minus the ambiguous letters. Kept as a string so the
# alphabet is readable in a traceback.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ID_LENGTH = 8

_ID_RE = re.compile(rf"^[{ALPHABET}]{{{ID_LENGTH}}}$")

# A campaign id is transcribable: words, digits, underscore and dash, no
# spaces or separators that would make it ambiguous in a path or a filename.
_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")

# Crockford's own confusion set, applied when a human types an id back in.
_CANON = {"I": "1", "L": "1", "O": "0", "U": "V"}

#: The kind letter an id starts with. Only the two kinds a person handles
#: physically — a batch and a sample are what get written on a plate, a vial
#: and a glove — so the other three stay unmarked rather than spending a
#: character on a distinction nobody transcribes. Each letter must be in
#: ALPHABET, which a test asserts.
PREFIX = {"batch": "B", "sample": "S"}

#: How much of a label a ``reflect`` id may carry. Four leaves at least three
#: random characters after a kind letter, which is what keeps the draw a draw.
MAX_LABEL = 4

STYLE_RANDOM = "random"
STYLE_REFLECT = "reflect"
STYLES = (STYLE_RANDOM, STYLE_REFLECT)

#: Draws per stem before trying a shorter one. Only reachable when a stem's
#: space is genuinely crowded (thousands of samples sharing four label
#: characters); the walk ends at a pure random draw either way.
_ATTEMPTS = 64


def mint(taken: Optional[Container[str]] = None, *, kind: str = "",
         label: str = "", style: str = STYLE_RANDOM) -> str:
    """A fresh record id, not in ``taken``.

    ``taken`` is anything supporting ``in`` — the store passes the ids already
    in the campaign, so a collision is impossible rather than unlikely.

    ``kind`` adds the kind letter (``PREFIX``), and ``style`` of
    ``"reflect"`` spends up to ``MAX_LABEL`` characters on ``label``. Both are
    optional: ``mint()`` with no arguments is the original random draw, which
    is what every caller that does not care about either still gets.
    """
    for stem in _stems(kind, label, style):
        for _ in range(_ATTEMPTS):
            candidate = stem + _draw(ID_LENGTH - len(stem))
            if taken is None or candidate not in taken:
                return candidate
    # Every stem was crowded. A bare draw is 32**8 and the loop that walked
    # here was bounded, so this is where minting insists rather than gives up.
    while True:
        candidate = _draw(ID_LENGTH)
        if taken is None or candidate not in taken:
            return candidate


def _draw(n: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(max(0, n)))


def _stems(kind: str, label: str, style: str) -> list:
    """The fixed heads to try, most informative first.

    Longest label stem, then shorter ones, then the kind letter alone, then
    nothing. Shortening is what makes a crowded label space a slower draw
    rather than a failure.
    """
    prefix = PREFIX.get(str(kind or "").lower(), "")
    out = []
    if style == STYLE_REFLECT:
        folded = fold_label(label)
        for n in range(min(MAX_LABEL, len(folded)), 0, -1):
            out.append(prefix + folded[:n])
    out.append(prefix)
    if prefix:
        out.append("")
    return out


def fold_label(value: object) -> str:
    """A label as id characters: upper-cased, ambiguity folded, rest dropped.

    ``A1`` stays ``A1``; ``Plate 12`` becomes ``PLATE12`` (truncated by the
    caller); a label with nothing usable in it folds to ``""``, which is how
    a reflect id falls back to a random one for that record alone.
    """
    text = value if isinstance(value, str) else str(value or "")
    folded = "".join(_CANON.get(ch, ch) for ch in text.upper())
    return "".join(ch for ch in folded if ch in ALPHABET)


def is_style(value: object) -> bool:
    return isinstance(value, str) and value in STYLES


def canonical(value: str) -> str:
    """A hand-typed record id folded onto the alphabet.

    Upper-cases, drops separators a person may add for legibility
    (``A1B2-C3D4``), and maps the characters the alphabet excludes onto what
    the typist meant. Returns the input unchanged when it cannot be folded;
    the caller decides whether that is an error.
    """
    if not isinstance(value, str):
        return value
    folded = re.sub(r"[\s_-]", "", value).upper()
    folded = "".join(_CANON.get(ch, ch) for ch in folded)
    return folded if _ID_RE.match(folded) else value


def is_record_id(value: object) -> bool:
    """Whether ``value`` is already a well-formed record id."""
    return isinstance(value, str) and bool(_ID_RE.match(value))


def is_campaign_id(value: object) -> bool:
    """Whether ``value`` is usable as a campaign id (3-64 chars, path-safe)."""
    return isinstance(value, str) and bool(_CAMPAIGN_ID_RE.match(value))


def as_campaign_id(value: object) -> str:
    """Fold a string (a folder name, usually) onto the campaign id alphabet.

    For ``ensure_campaign``, which mints an id from a directory name
    nobody chose as an id. A name that is already usable is returned
    unchanged, so an explicit id a person typed is never rewritten.
    """
    text = value if isinstance(value, str) else str(value or "")
    if is_campaign_id(text):
        return text
    folded = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_-")[:64]
    folded = re.sub(r"^[^A-Za-z0-9]+", "", folded)
    if not is_campaign_id(folded):
        # Nothing usable survived (an empty or all-punctuation name): a
        # dated fallback beats refusing to create the campaign.
        folded = f"campaign_{datetime.now():%m%d%y_%H%M%S}"
    return folded
