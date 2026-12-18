"""Match declaration roles, including children that are hidden behind an overload index."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import math
import re

from .backend import current_backend
from . import constraints
from .discovery import fields, pieces
from .operations import expand, numeric_types, recall, score
from .tokenizer import words

# These are relations, not identifiers: match them in either language.
_ROLES = (
    ("init", r"构造|创建|新建|实例化|初始化|\b(?:new|construct\w*|creat\w+|instantiat\w+|initializ\w+|build)\b"),
    ("get", r"获取|得到|取得|读取|获得|\b(?:get|fetch|obtain|retrieve|read)\b"),
    ("set", r"设置|写入|配置|启用|指定|修改|\b(?:set|write|configure|enable|specify|change)\b"),
    ("is", r"判断|检查|是否|\b(?:is|whether|check|test|tell)\b"),
    ("try", r"尝试|失败返回|不抛|\b(?:try|without throwing|if available)\b|\bNone\b"),
    ("write", r"输出|写入|写出|\b(?:print|output|emit|write)\b"),
    ("read", r"读[取出]?|\b(?:read|consume)\b"),
    ("writeln", r"换行|另起一行|\b(?:new ?line|line break)\b"),
    ("parse", r"解析|\bpars(?:e|ing)\b"),
    ("add", r"加入|累加|加上|加法|添加|\b(?:add|insert|increase)\b"),
    ("sub", r"减去|减法|相减|扣减|\b(?:subtract|decrease|minus)\b"),
    ("size", r"长度|数量|大小|多少[个字]|\b(?:number of|size|length|count)\b"),
)
_PATTERNS = tuple((role, re.compile(expr, re.I | re.ASCII)) for role, expr in _ROLES)
_TYPE = re.compile(r"[A-Z][a-zA-Z0-9_]+")
_ATOMIC = re.compile(r"原子|\batomic(?:ally)?\b", re.I | re.ASCII)


def query_terms(query, plan):
    latin, han, pairs, triples = pieces(query)
    terms = expand(query.lower(), latin, pairs, triples)
    hints = {w for w in (*plan.hints, *plan.concepts) if w.isascii()}
    roles = {role for role, pattern in _PATTERNS if pattern.search(query)}
    terms |= roles | hints
    numbers = numeric_types(query.lower())
    if numbers and _ATOMIC.search(query):
        terms.update("atomic" + n for n in numbers)
    types = {s.lower() for s in words(query) if _TYPE.fullmatch(s)} | numbers
    return terms, roles, types, numbers, latin, han, pairs, triples


@lru_cache(maxsize=2048)
def declaration(title, package, summary, signature):
    owner, name, subject, action, scope, surface, chars, pairs, triples, meaning, contract = fields(
        title, package, summary, signature)
    owner, name = owner.lower(), name.lower()
    subject = subject | ({owner} if owner else set())
    action = action | {name}
    names = subject | action
    types = {w.lower() for w in _TYPE.findall(signature)}
    actual = set(numeric_types(title.lower()))
    # Identify explicit type annotations independently of parameter names.
    params = signature.partition("(")[2].rpartition(")")[0]
    inputs = {w.lower() for w in _TYPE.findall(params)}
    return (owner, name, subject, action, scope, names, inputs, types, contract, actual,
            surface, chars, pairs, triples, meaning, names | scope | meaning | contract)


@lru_cache(maxsize=64)
def overloads(backend, key):
    return [r for r in backend.children(key)
            if r["kind"] == "api-member" and r.get("availability") != "quarantined"]


def pool(initial, terms, types, domains, choices):
    # Start from the fitted discovery order. Also search globally for free
    # functions: a type appearing in a question may be an argument, not an owner.
    selected = {}
    for _, r in initial.ranked[:14]:
        selected[r["id"]] = r
    if not choices:
        for r in initial.pool[:8]:
            selected[r["id"]] = r
    if not choices or types:
        for r in list(recall(terms, domains))[:12]:
            if r.get("availability") != "quarantined":
                selected[r["id"]] = r
    for r in tuple(selected.values()):
        if r["kind"] == "api-member-index":
            # Prefer requested parameter types before bounding large families.
            children = overloads(current_backend(), r["id"])
            if types and len(children) + len(selected) > 64:
                children = sorted(children, key=lambda c: -len(
                    types.intersection(x.lower() for x in _TYPE.findall(c.get("signature", "")))))
            for child in children:
                if len(selected) >= 64:
                    break
                selected[child["id"]] = child
    return selected.values()


def features(query, plan, domains, choices, initial):
    terms, roles, types, numbers, latin, han, pairs, triples = query_terms(query, plan)
    rows = []
    for r in pool(initial, terms, types, domains, choices):
        sig = " ".join(r.get("signatures") or [r.get("signature", "")])[:512]
        target = declaration(r["title"], r.get("package", ""), r.get("summary", ""), sig)
        rows.append((r, target))
    counts = Counter(t for _, f in rows for t in f[-1] | f[12] | f[13] | f[7])
    rarity = {t: math.log((len(rows) + 1) / n) for t, n in counts.items()}
    common = [int(query.isascii()), len(terms), len(latin), len(numbers), len(types), len(roles), len(choices)]
    for r, target in rows:
        owner, name, subject, action, scope, names, inputs, decl_types, contract, actual, surface, chars, bi, tri, meaning, content = target
        given = types - {owner}
        row = [*common, int(owner in latin), int(name in latin), int(owner in terms), int(name in terms),
               int(name == "init"), int("init" in roles), int(not owner), int(r["kind"] == "api-member-index"),
               int(bool(given and given <= inputs)), int(bool(numbers and actual and numbers.isdisjoint(actual))),
               int(bool(subject & terms and action & terms)), len(given - decl_types),
               len(names - terms), len(terms - content), len(numbers - actual), len(roles & action)]
        for source, field in (
            (terms, subject), (terms, action), (terms, scope), (terms, names), (terms, inputs),
            (terms, decl_types), (given, inputs), (numbers, actual), (terms, contract),
            (terms, meaning), (terms, content), (latin, surface), (han, chars), (pairs, bi), (triples, tri),
        ):
            shared = field & source
            n = len(shared)
            row.extend((n, n / max(1, len(field)), n / max(1, len(source)),
                        math.fsum(rarity.get(t, 0) for t in shared)))
        yield r, row


def refine(query, plan, domains, choices, initial, hits, args):
    """Reconsider the winner only with independent evidence about the contract."""
    from .operation_ranker import cues
    from .operation_model import INTENT

    if hits and hits[0].approximate:
        return hits
    first = hits[0].record if hits else {}
    kind = first.get("kind")
    intent = math.fsum(INTENT.get(k, 0) for k in cues(query))
    create = constraints.building(query)
    pair = constraints.contrast(query)
    opposed = bool(pair[0])
    if intent < 0 and not (create or opposed):
        return hits
    if kind not in {None, "api-member", "api-member-index", "api-type", "guide-leaf"} and not (
            opposed and kind == "example-leaf"):
        return hits
    if kind in {"guide-leaf", "example-leaf"} and re.search(r"示例|例子|样例|导入|\b(?:imports?|examples?|sample)\b", query, re.I):
        return hits
    # Skip ordinary single-receiver and low-intent searches unless they
    # contain a type constraint or a construction request.
    if not create and not opposed and kind and kind != "api-member-index" and (choices or intent < 1):
        if (not numeric_types(query.lower()) and not _PATTERNS[0][1].search(query)
                and sum(bool(_TYPE.fullmatch(w)) for w in words(query)) < 2):
            return hits
    from .contract_model import TREES

    ranked = [(score(row, TREES), r, row) for r, row in features(query, plan, domains, choices, initial)]
    ranked.sort(key=lambda item: -item[0])
    if not ranked:
        return hits
    selected = constraints.prefer(query, ranked, pair) if opposed else None
    if create and selected is None:
        selected = constraints.constructor(query, ranked)
    if kind == "example-leaf" and selected is None:
        return hits
    best, record, row = selected or ranked[0]
    if record["id"] == first.get("id") or (intent < 0 and not selected):
        return hits
    if constraints.keep_receiver(query, first, record):
        return hits
    gap = best - max(0, next((v for v, r, _ in ranked if r is not record), 0))
    old = next((v for v, r, _ in ranked if r["id"] == first.get("id")), -math.inf)
    # Overload, scalar width, an explicit argument, or a requested constructor.
    if not hits and not (intent >= 1 and gap >= 2 and row[8]):
        return hits
    child = kind == "api-member-index" and record.get("parent") == first["id"]
    numeric, named, exact_args = row[3], row[7], row[15]
    constructor, requested = row[11:13]
    precise = numeric or (named and exact_args) or (constructor and requested)
    promote = (not hits or selected is not None or (child and gap > .25) or (precise and best >= 0 and best - old >= .5)
               or (not choices and intent >= 2 and gap >= 2 and old < 0))
    if not promote and not (precise and best >= -1.5 or not choices and intent >= 1 and best >= 1):
        return hits
    place = 0 if promote else min(len(hits), 2)
    previous = next((i for i, hit in enumerate(hits) if hit.record["id"] == record["id"]), None)
    if previous is not None:
        if previous <= place:
            return hits
        hit = hits.pop(previous)
    else:
        from .hybrid import fields_for
        from .models import Hit
        from .query import folded_term_present

        _, text = fields_for(record)
        hit = Hit(0, record, tuple(t for t in plan.primary if folded_term_present(text, t)))
    if getattr(args, "explain", False):
        hit.evidence += (f"contract-margin={best:.3f}", f"contract-gap={gap:.3f}")
        if selected:
            hit.evidence += ("explicit-construction" if row[11] else "explicit-operation",)
    hits.insert(place, hit)
    base = hits[0 if place else 1].score if len(hits) > 1 else 100000
    for i, entry in enumerate(hits[:6]):
        entry.score = base + (6 - i) * 1000
    return hits
