"""Deterministic FTS5 preprocessing, shared by imports, edits and queries."""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from typing import Iterator

# unicode61 treats a long span of Han text as one token by default. Segment it
# before FTS sees it. A code symbol next to Chinese characters is still atomic.
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[\u3400-\u9fff]+")
_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")
_NOISE = re.compile(r"(?m)^\s*(?:<!--\s*cj-doc\b.*?-->|\[←[^\n]+|\x60{3}[^\n]*)\s*$")


def words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text))


@lru_cache(maxsize=16384)
def parts(word: str) -> tuple[str, ...]:
    """Expose e.g. HTTP, bigEndian, ffi and underscore-separated names."""
    values = _PART.findall(word)
    found = [x for x in values if len(x) >= 2]
    if len(values) > 2:
        found.extend(("".join(values[1:]), "".join(values[:-1])))
    if word.lower() == "cffi":
        found.append("ffi")
    return tuple(dict.fromkeys(x.casefold() for x in found if x != word))


def tokens(text: str, *, split_symbols: bool = True) -> Iterator[str]:
    for word in words(text):
        if word.isascii():
            yield word.casefold()
            if split_symbols:
                yield from parts(word)
        elif len(word) == 1:
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i : i + 2]


def index_values(
    doc_id: str, title: str, summary: str, body: str,
    signature: str, signatures: str | list[str],
) -> tuple[str, str, str, str]:
    """Values for the four contentless FTS columns in canonical order."""
    if isinstance(signatures, str):
        signatures = json.loads(signatures or "[]")
    symbols = " ".join([doc_id, signature or "", *(signatures or [])])
    # Retain the entire body (including examples), omitting only navigation and
    # test-runner metadata. Long index pages naturally receive BM25 length costs.
    return (
        " ".join(tokens(symbols)),
        " ".join(tokens(title)),
        " ".join(tokens(summary)),
        " ".join(tokens(_NOISE.sub("", body), split_symbols=False)),
    )
