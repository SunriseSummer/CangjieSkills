"""Compare operation candidates using their subject, action, contract and local competition."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from functools import lru_cache

from .backend import current_backend
from .discovery import fields, pieces, _STOP
from .lexicon import TERMS
from .operation_terms import COMPOUNDS, TERMS as ADDITIONS
from .signals import fts_expression
from .tokenizer import words

LINEAR_SCORE = 6  # first prior feature in each row
_NOISE = _STOP | set("can would as on should could result there any represent given get set instance object".split())
_LOOKUP = defaultdict(set)
for _row in TERMS + ADDITIONS + COMPOUNDS:
    _token, *_alternatives = _row.split()
    for _term in _alternatives:
        _LOOKUP[_term.replace("_", " ")].add(_token)

_LONG = tuple(t for t in _LOOKUP if (len(t) > 3 and not t.isascii()) or " " in t)
_COMPOUND_NAMES = {entry.split()[0] for entry in COMPOUNDS}
_NUMERIC = re.compile(r"(?:u?int|float)(?:8|16|32|64)")
_WIDTH = re.compile(r"(?<!\d)(?:8|16|32|64)(?!\d)")
_PRECISION = re.compile(r"半精度|单精度|双精度|\b(?:half|single|double)(?=[ -]+(?:precision|float))|\bdouble\b(?!-)")


def numeric_types(text):
    """Normalize signedness and precision before splitting compound identifiers."""
    exact = set(_NUMERIC.findall(text))
    if exact:
        return exact
    if m := _PRECISION.search(text):
        return {"float" + {"半精度": "16", "half": "16", "单精度": "32", "single": "32"}.get(m[0], "64")}
    if re.search(r"无符号|unsigned", text):
        family = "uint"
    elif re.search(r"浮点|float", text):
        family = "float"
    elif re.search(r"有符号|整[数型]|signed|integer", text):
        family = "int"
    else:
        return set()
    return {family + m[0] for m in _WIDTH.finditer(text)}


def expand(text, latin, pairs, triples):
    """Keep literal evidence separate from translations and related word forms."""
    out = set(latin) - _NOISE
    for word in latin:
        if len(word) < 4:
            continue
        if word.endswith("ies"):
            out.add(word[:-3] + "y")
        for suffix in ("s", "es", "ing", "ed", "ion", "able"):
            if word.endswith(suffix) and len(word) >= len(suffix) + 3:
                stem = word[:-len(suffix)]
                out.update((stem, stem + "e"))
                if stem[-1] == stem[-2]:
                    out.add(stem[:-1])
    for key in (out | pairs | triples) & _LOOKUP.keys():
        out.update(_LOOKUP[key])
    for key in _LONG:
        if key in text:
            out.update(_LOOKUP[key])
    out.update(numeric_types(text))
    # Restore contiguous compound names after case or word-boundary splitting.
    for group in re.findall(r"[a-z0-9]+(?:[- ]+[a-z0-9]+)+", text):
        parts = re.split(r"[- ]+", group)
        for n in (2, 3, 4):
            for i in range(len(parts) - n + 1):
                join = "".join(parts[i:i + n])
                if join in _COMPOUND_NAMES:
                    out.add(join)
    return out - _NOISE


@lru_cache(maxsize=1536)
def concepts(title, package, summary, signature):
    _, _, subject, action, scope, latin, han, bi, tri, meaning, sig = fields(
        title, package, summary, signature
    )
    subject = subject - _NOISE
    action = action - _NOISE
    contract = sig - subject - action - _NOISE
    names = subject | action
    content = names | scope | meaning | contract
    actual = set(_NUMERIC.findall(title.lower()))
    returned = set(_NUMERIC.findall(signature.lower()))
    return (subject, action, names, scope, meaning, contract, content, latin, han, bi, tri, actual, returned)


def recall(terms, domains):
    expr = fts_expression(sorted(terms, key=lambda t: (-len(t), t))[:20])
    if expr:
        yield from (r for r, _ in current_backend().candidates(
            f"title : ({expr})", domains, {"api-member", "api-member-index"}, weighted=True, limit=24
        ))


def candidates(initial, terms, domains, choices):
    # Reuse the linear pass: retain the best matches from both its original
    # lexical order and its learned order. Additional recall only uses titles.
    selected = {}
    linear = {r["id"]: (i, v) for i, (v, r) in enumerate(initial.ranked)}
    lexical = {r["id"]: i for i, r in enumerate(initial.pool)}
    extra = {}
    for _, r in initial.ranked[:12]:
        selected[r["id"]] = r
    if not choices:
        for r in initial.pool[:10]:
            selected[r["id"]] = r
        for i, r in enumerate(recall(terms, domains)):
            if r.get("availability") != "quarantined":
                extra[r["id"]] = i
                if i < 10:
                    selected[r["id"]] = r
    for key, r in selected.items():
        index, score = linear.get(key, (64, -10))
        signature = " ".join(r.get("signatures") or [r.get("signature", "")])[:512]
        target = concepts(r["title"], r.get("package", ""), r.get("summary", ""), signature)
        yield r, target, [score, index, lexical.get(key, 64), extra.get(key, 64)]


def features(query, plan, domains, choices, initial):
    latin, han, pairs, triples = pieces(query)
    terms = expand(query.lower(), latin, pairs, triples)
    hints = set(plan.hints) | set(plan.concepts)
    terms.update(w for w in hints if w.isascii() and w not in _NOISE)
    matches = list(candidates(initial, terms, domains, choices))
    whole = "".join(x.lower() for x in words(query) if x.isascii())
    # A phrase occurring in a single candidate is stronger evidence than
    # one common to every competing declaration (e.g. queue, get, value).
    counts = Counter(t for _, target, _ in matches for t in target[6] | target[9] | target[10])
    rarity = {t: math.log((len(matches) + 1) / n) for t, n in counts.items()}
    explain = int(bool(re.search(
        r"示例|语法|为什么|规则|场景|报错|编译|代码|\b(?:example|syntax|error|why|compile|code)\b", query, re.I)))
    common = [int(query.isascii()), int(bool(choices)), len(query), len(terms), explain, initial.ranked[0][0]]
    numbers = numeric_types(query.lower())
    sources = [terms] * 7 + [latin, han, pairs, triples, numbers, numbers]
    for record, target, prior in matches:
        subject, action, names = target[:3]
        owner, _, name = record["title"].partition(".")
        owner = owner.split("<")[0].lower()
        name = name.split("(")[0].split("<")[0].lower()
        missing = names - terms
        row = [
            int(owner in terms), int(name in terms), len(missing), int(bool(terms & target[-2])),
            int(bool(numbers and target[-2] and not numbers & target[-2])),
            int(bool(numbers and target[-1] and not numbers & target[-1])),
            *prior, *common, len(subject & terms), len(action & terms),
            int(bool(subject & terms) and bool(action & terms)), int(names <= terms),
            int(len(owner) > 2 and owner in whole), int(len(name) > 2 and name in whole),
            int(owner in hints), int(name in hints), int(owner in latin), int(name in latin),
            int(record["kind"] == "api-member-index"), int(name == "init"),
            int(any(t.isdigit() for t in terms & names)),
            int(any(t.isdigit() for t in names - terms)),
        ]
        for source, field in zip(sources, target, strict=True):
            shared = field & source
            n = len(shared)
            row.extend((n, n / max(1, len(source)), n / max(1, len(field)), len(field),
                        math.fsum(rarity.get(t, 0) for t in shared)))
        yield record, row


def score(row, trees):
    total = 0.
    for layers, leaves in trees:
        i = 0
        for feature, cut in layers:
            i = 2 * i + (row[feature] > cut)
        total += leaves[i]
    return total
