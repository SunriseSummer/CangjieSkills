"""Learned local competition among declarations of a named receiver."""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

from .backend import current_backend
from .models import Hit
from .query import folded_term_present
from .signals import STOP, Plan
from .symbols import reference
from .tokenizer import parts, words

_NAME = re.compile(r"\b[A-Z][A-Za-z_0-9]+\b", re.ASCII)
_COMMON = frozenset("的了在哪我这是一要就和能个有到用把中上不以为可将从它里也时吗来")
_OTHER = re.compile(
    r"示例|例子|语法|区别|为什么|为何|原因|报错|编译|场景|规则|限制|"
    r"\b(?:example|why|syntax|compile|error|cj\w+|func|let|var|class|struct|enum|where)\b",
    re.ASCII | re.I,
)
_ACTION = re.compile(
    r"如何|怎么|怎样|哪个|读取|获取|设置|查询|返回|判断|调用|构造|转换|\b(?:how|what|which|get|set)\b",
    re.ASCII | re.I,
)


def member_question(text):
    """An API lookup may contain an action but not a request for a guide or example."""
    return not _OTHER.search(text) and not re.search(
        r"示范|样例|如何实现|不支持|不可用|递归|\b(?:sample|unsupported|recurs\w*)", text, re.I | re.ASCII
    )


@lru_cache(maxsize=1)
def type_names(backend):
    names = {}
    for key, title, domain in backend.connection().execute(
        "SELECT id,title,domain FROM documents WHERE kind='api-type' ORDER BY id"
    ):
        if match := _NAME.match(title):
            names.setdefault(match[0], []).append((key, domain))
    return names


def candidates(query, terms, domains):
    if "api" in domains or "all" in domains:
        domains = set()
    if domains and not domains.intersection({"std", "stdx"}):
        return None
    if not (names := _NAME.findall(query)) or reference(query):
        return None
    plan = Plan.build(query, terms, True)
    if not plan.question:
        return None
    backend = current_backend()
    choices = [
        (name, key) for name in dict.fromkeys(names) for key, domain in type_names(backend).get(name, ())
        if not domains or domain in domains
    ]
    if not 1 <= len(choices) <= 3:
        return None
    return choices, plan


def pieces(text, owner):
    latin, han, pairs, triples = set(), set(), set(), set()
    for word in words(text):
        if word == owner:
            continue
        if word.isascii():
            for t in (word.lower(), *parts(word)):
                if t not in STOP:
                    latin.add(t)
                    if len(t) > 4 and t.endswith("s"):
                        latin.add(t[:-1])
        else:
            han.update(word)
            pairs.update(word[i : i + 2] for i in range(len(word) - 1))
            triples.update(word[i : i + 3] for i in range(len(word) - 2))
    return latin, han - _COMMON, pairs - STOP, triples


@lru_cache(maxsize=96)
def siblings(backend, owner, key):
    items = []
    for record in backend.children(key):
        if record["kind"] not in {"api-member", "api-member-index"} or record.get("availability") == "quarantined":
            continue
        name = record["title"].rsplit(".", 1)[-1]
        summary = pieces(record.get("summary", ""), owner)
        signature = " ".join(record.get("signatures") or [record.get("signature", "")])
        fields = (pieces(name, owner)[0], *summary, pieces(signature, owner)[0])
        items.append((record, name, fields))
    counts = Counter(term for _, _, fields in items for term in set().union(*fields))
    return items, counts


def features(query, choices, plan):
    backend = current_backend()
    literal = set(words(query))
    for pos, (owner, key) in enumerate(choices):
        items, counts = siblings(backend, owner, key)
        if not items:
            continue
        latin, han, pairs, triples = pieces(query, owner)
        hints = set(plan.hints) | set(plan.concepts)
        hints.discard(owner.lower())
        common = (
            1, int(pos == 0), int(query.isascii()), int(bool(_ACTION.search(query))),
            int(bool(_OTHER.search(query))), int(len(choices) == 1), int(query.startswith(owner)),
            int(query.endswith(("?", "？"))), math.log1p(len(items)), math.log1p(len(query)),
        )
        for record, name, fields in items:
            # 10 shared features, 6 declaration features and 5 overlap
            # statistics for each of the six aligned fields. No document IDs.
            vector = [
                *common, int(name in literal), int(name.lower() in latin),
                int(record["kind"] == "api-member-index"), int(name == "init"),
                len(hints & fields[0]), len(hints & fields[3]),
            ]
            for source, target in zip((latin, latin, han, pairs, triples, latin), fields, strict=True):
                match = source & target
                n = len(match)
                vector.extend((
                    math.log1p(n), n / max(1, len(target)), n / max(1, len(source)),
                    math.fsum(1 / counts[t] for t in match), math.log1p(len(target)),
                ))
            yield record, vector


def score(row, weights):
    return sum(x * w for x, w in zip(row, weights, strict=True))


class Ranking:
    def __init__(self, query, plan, ranked, choices=(), source="receiver", pool=()):
        self.query = query
        self.plan = plan
        self.ranked = ranked
        self.pool = pool
        self.choices = choices
        self.source = source
        # Compete both with the next sibling and the outside option (zero).
        self.gap = ranked[0][0] - max(0.0, ranked[1][0] if len(ranked) > 1 else 0.0)
        self.confident = self.gap >= 2.5

    def hits(self, args, limit=None, floor=0, prefer=None):
        from .hybrid import fields_for

        result = []
        for margin, record in self.ranked[:limit or max(args.max_results, (prefer or 0) + 1)]:
            if margin <= floor:
                break
            _, text = fields_for(record)
            matched = tuple(t for t in self.plan.primary if folded_term_present(text, t))
            why = ()
            if getattr(args, "explain", False):
                why = (f"{self.source}-margin={margin:.3f}", f"{self.source}-gap={self.gap:.3f}")
            result.append(Hit(100000 + round(1000 * margin), record, matched, evidence=why))
        if prefer and prefer < len(result):
            promoted = result.pop(prefer)
            promoted.score = result[0].score + 1
            if getattr(args, "explain", False):
                promoted.evidence += ("lexical-agreement",)
            result.insert(0, promoted)
        return result[:limit or args.max_results]

    def combine(self, hits, args):
        if not hits:
            return self.hits(args, limit=max(5, args.max_results)) if _ACTION.search(self.query) else hits
        # A local tie must not overrule a strong global candidate. With
        # intermediate evidence, resolve a type overview to its own member.
        first = hits[0].record
        candidate = self.ranked[0][1]
        overview = first["id"] == candidate["parent"]
        sibling = first.get("parent") == candidate["parent"] and first["kind"] == "api-member"
        if (overview and self.gap >= 1.5) or (sibling and self.gap >= 2.0):
            for i, hit in enumerate(hits[1:5], 1):
                if hit.record["id"] == candidate["id"]:
                    hit.score = hits[0].score + 1
                    if getattr(args, "explain", False):
                        hit.evidence += (f"receiver-gap={self.gap:.3f}",)
                    hits.insert(0, hits.pop(i))
                    break
        return hits


def rank(query, terms, domains):
    if not (options := candidates(query, terms, domains)):
        return None
    # Qualified packages, flags and tool names have their own support checks.
    if re.search(r"\b(?:stdx?\.\w+|cj\w+\b)|--[A-Za-z]", query, re.ASCII):
        return None
    from .receiver_model import WEIGHTS

    choices, plan = options
    ranked = [(score(row, WEIGHTS), record) for record, row in features(query, choices, plan)]
    if not ranked:
        return None
    ranked.sort(key=lambda x: -x[0])
    ranking = Ranking(query, plan, ranked, choices)
    if ranking.confident:
        # An explicit member word can conflict with a strong match on other
        # words in the description. Resolve only when both signals agree.
        literal = set(plan.primary) - STOP
        def named(record):
            return record["title"].rsplit(".", 1)[-1].lower() in literal
        if not named(ranked[0][1]) and any(named(r) for _, r in ranked[1:5]):
            from .discovery import predict

            other = predict(query, plan, domains, choices)
            if other and other.gap > 0 and named(other.ranked[0][1]):
                other.confident = True
                return other
    return ranking


def declarations(local, args, domains, *, qualified):
    """Apply contract refinement without letting a global route lose an explicit package."""
    from .constraints import building, contrast

    found = local.hits(args, limit=max(5, args.max_results))
    if not found or qualified:
        return found
    query = local.query
    if found[0].record["kind"] == "api-member-index" or building(query) or contrast(query)[0]:
        from . import contracts, discovery

        initial = discovery.predict(query, local.plan, domains, local.choices)
        if initial:
            return contracts.refine(query, local.plan, domains, local.choices, initial, found, args)
    return found
