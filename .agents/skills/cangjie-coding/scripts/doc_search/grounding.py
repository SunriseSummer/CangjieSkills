"""Score a requested operation within a type, even when only its concept was named."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import math
import re

from . import discovery, operations, receiver
from .backend import current_backend
from .symbols import reference
from .tokenizer import words

_GENERIC = re.compile(r"(?<=[a-zA-Z0-9])<[\w., ]{1,100}>", re.ASCII)
_QUALIFIED = re.compile(r"\b(?:stdx?\.|cj\w+\b)|--[a-zA-Z]", re.ASCII)
# Compositional cues apply across receivers. Keep opposed actions distinct.
_CUES = (
    (r"按条件|符合条件|满足条件|\bpredicate\b", "if"),
    (r"获取|取值|\b(?:get|retrieve|poll)\b", "get"),
    (r"队头|头部|首个|\b(?:head|front|first)\b", "first"),
    (r"队尾|尾部|末尾|\b(?:tail|back|last)\b", "last"),
    (r"转为?数组|\bto an array\b", "toArray"),
    (r"\b(?:ascii)\b", "ascii"),
    (r"判空|是否为空|有没有元素|\b(?:is|are|if|whether) .{0,36}\bempty\b", "isEmpty"),
    (r"清空|清除所有|清掉|全部删掉|\b(?:empty (?:an?|the|my)|clear|remove all)\b", "clear"),
    (r"有多少|几[项个条]|元素[数个]|\b(?:how many|number of (?:items|entries|elements))\b", "size"),
    (r"去掉|删掉|去除|删除|出队|\b(?:strip|drop|remove|pop|dequeue)\b", "remove"),
    (r"前缀|开头的|\bprefix\b", "prefix"),
    (r"后缀|末尾的|\bsuffix\b", "suffix"),
    (r"(?:拷贝|复制|转|转换).{0,6}数组|\b(?:copy|convert) .{0,32}\barray\b", "toArray"),
    (r"非阻塞|不阻塞|立即返回|\b(?:non.blocking|without (?:blocking|waiting)|poll)\b", "try"),
    (r"\b(?:line|newline)\b|一行|换行", "ln"),
    (r"\b(?:trailing|right)\b|右侧|末尾|结尾", "end"),
    (r"\b(?:leading|left)\b|左侧|开头|起始", "start"),
    (r"空白|\bwhitespace\b", "trim"),
    (r"\b(?:swap|exchange)\b|交换|置换", "swap"),
    (r"\b(?:assign|store)\b|赋值|存入", "store"),
    (r"\b(?:subtract|decrement|minus)\b|减去|减法|自减", "sub"),
    (r"\b(?:advance|later|add|enqueue|insert|increment)\b|增加|往后|推迟|入队|插入|自增", "add"),
    (r"\b(?:lower bound|minimum)\b|最小值|下限|最小的", "min"),
    (r"\b(?:upper bound|maximum|largest)\b|最大值|上限|最大的", "max"),
)
_CUES = tuple((re.compile(pattern, re.I | re.ASCII), word.lower()) for pattern, word in _CUES)


@lru_cache(maxsize=1)
def aliases(backend):
    return {name.lower(): name for name in receiver.type_names(backend)}


def owners(text, terms, domains):
    """Do not treat a generic argument as the receiver of a call."""
    backend = current_backend()
    types = receiver.type_names(backend)
    explicit = [word for word in words(text) if word in types]
    names = aliases(backend)
    inferred = {t for t in terms if t in names and len(t) >= 4}
    if not explicit:
        # Prefer the longest unambiguous compound over generic fragments.
        plain = re.sub(r"[- ]backed |\s+", " ", text.lower())
        tokens = re.findall(r"[a-z0-9]+", plain)
        for i in range(len(tokens)):
            for width in (2, 3, 4):
                word = "".join(tokens[i:i + width])
                if word in names and i + width <= len(tokens):
                    inferred.add(word)
        if re.search(r"双端队列|double.ended queue", text, re.I):
            inferred.add("arraydeque")
        if re.search(r"链式?阻塞队列", text):
            inferred.add("linkedblockingqueue")
        if re.search(r"atomic|原子", text, re.I):
            types_used = operations.numeric_types(text.lower())
            if not types_used and re.search(r"\bbyte\b|字节", text, re.I):
                types_used.add("uint8")
            atomic = {"atomic" + t for t in types_used if "atomic" + t in names}
            inferred = atomic or inferred
    # In 'hash map' the role of Map is already covered by HashMap.
    inferred = sorted(t for t in inferred if not any(t != u and t in u for u in inferred))
    choices = []
    for name in dict.fromkeys(explicit or [names[t] for t in inferred]):
        keys = [k for k, d in types[name] if not domains or d in domains or domains & {"api", "all"}]
        if len(keys) == 1:
            choices.append((name, keys[0]))
    return choices if 1 <= len(choices) <= 3 else []


@lru_cache(maxsize=128)
def family(backend, key):
    rows = []
    for r in backend.children(key):
        if r["kind"] not in {"api-member", "api-member-index"} or r.get("availability") != "documented":
            continue
        name = r["title"].rsplit(".", 1)[-1]
        if not name.isidentifier():
            continue
        sig = " ".join(r.get("signatures", ()))[:512]
        fields = discovery.fields(r["title"], r["package"], r["summary"], sig)
        action = fields[3] | {name.lower()}
        rows.append((r, name, action, fields[9], fields[7], fields[8], fields[10]))
    counts = Counter(t for row in rows for t in set().union(*row[2:]))
    return rows, counts


def actions(text):
    """Combine modifiers with verbs before matching against real declarations."""
    cues = {word for rx, word in _CUES if rx.search(text)}
    for verb, qualifiers in (("try", ("add", "remove", "get")), ("remove", ("if", "suffix", "prefix")),
                             ("trim", ("ascii",)), ("add", ("first", "last")), ("remove", ("first", "last"))):
        if verb in cues:
            cues.update(verb + q for q in qualifiers if q in cues)
    if "trim" in cues:
        root = "trimascii" if "ascii" in cues else "trim"
        cues.update(root + q for q in ("start", "end") if q in cues)
    if re.search(r"atomic|原子", text, re.I):
        from .constraints import contrast
        cues.update(contrast(text)[0])
        cues.update("fetch" + t for t in ("add", "sub") if t in cues)
        if re.search(r"替换|交换|exchange|swap", text, re.I):
            cues.add("swap")
        if re.search(r"写入|\bwrite\b", text, re.I):
            cues.add("store")
    return {t for t in cues if not any(t != u and t in u for u in cues)}


CUE_MATCH = 7  # Exact match of a composed action, before overlap statistics.


def features(query, domains):
    text = _GENERIC.sub("", query)
    latin, _, pairs, triples = discovery.pieces(text)
    terms = operations.expand(text.lower(), latin, pairs, triples)
    choices = owners(text, terms, domains)
    if not choices:
        return
    cues = actions(text)
    literal = set(words(text))
    for pos, (owner, key) in enumerate(choices):
        rows, counts = family(current_backend(), key)
        action_terms = (terms | cues) - discovery.fragments(owner) - {owner.lower()}
        for r, name, parts, meaning, bi, tri, signature in rows:
            common = [
                1, int(query.isascii()), int(owner in literal), int(pos == 0), len(choices),
                int(name in literal), int(name.lower() in action_terms), int(name.lower() in cues),
                int(name.startswith("is")), int(name == "init"), int(r["kind"] == "api-member-index"),
                math.log1p(len(rows)), math.log1p(len(text)), len(cues & parts), len(cues - parts),
            ]
            for source, target in ((action_terms, parts), (action_terms, meaning), (pairs, bi),
                                   (triples, tri), (action_terms, signature)):
                shared = source & target
                common.extend((math.log1p(len(shared)), len(shared) / max(1, len(target)),
                               len(shared) / max(1, len(source)), math.fsum(1 / counts[t] for t in shared)))
            yield owner, r, common


def eligible(query, plan):
    return (plan.question and len(query) <= 200 and not _QUALIFIED.search(query)
            and not reference(query) and receiver.member_question(query))


def refine(query, plan, domains, hits, args):
    """Require agreement between action parsing and the learned sibling ranking."""
    if not eligible(query, plan) or (hits and hits[0].approximate):
        return hits
    from .grounding_model import WEIGHTS

    ranked = [(receiver.score(row, WEIGHTS), name, r, row) for name, r, row in features(query, domains)]
    if not ranked:
        return hits
    ranked.sort(key=lambda x: -x[0])
    score, owner, record, row = ranked[0]
    if hits and hits[0].record["id"] == record["id"]:
        return hits
    action = record["title"].rsplit(".", 1)[-1]
    explicit = owner in words(query)
    gap = score - ranked[1][0] if len(ranked) > 1 else score
    direct = bool(row[CUE_MATCH]) and action.lower() not in {"get", "first", "last", "start", "end", "try"}
    # A specific compound such as a nonblocking read can disambiguate
    # close siblings. A generic verb or an unrelated type cannot.
    margin = .15 if explicit and any(c.isupper() for c in action[1:]) and score >= 1 else .5
    if not (direct and (explicit or len(discovery.fragments(owner)) >= 2)
            and score >= -2 and gap >= margin):
        if hits or not explicit or score < 1 or gap < 1:
            return hits
    if hits:
        top = hits[0].record
        if top["kind"] not in {"guide-leaf", "api-member", "api-member-index", "api-type"}:
            return hits
        # A named receiver and member outrank a paraphrase. A standalone
        # English verb can have a different sense ("remove all", "clear").
        top_owner, _, top_name = top["title"].partition(".")
        if (top["kind"] == "api-member" and top_name in words(query)
                and top_owner.split("<")[0] in words(query)):
            return hits
    from .scoped import api_hit

    match = api_hit(query, record, "operation-agreement")
    match.score = hits[0].score + 1 if hits else 100000
    if getattr(args, "explain", False):
        match.evidence += (f"local-score={score:.3f}", f"sibling-gap={gap:.3f}")
    return [match, *(h for h in hits if h.record["id"] != record["id"])]
