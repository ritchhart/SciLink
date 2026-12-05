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


def mint(taken: Optional[Container[str]] = None) -> str:
    """A fresh record id, not in ``taken``.

    ``taken`` is anything supporting ``in`` — the store passes the ids already
    in the campaign, so a collision is impossible rather than unlikely.
    """
    while True:
        candidate = "".join(secrets.choice(ALPHABET) for _ in range(ID_LENGTH))
        if taken is None or candidate not in taken:
            return candidate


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
