"""Resolve opposing contracts that a bag of overlapping terms cannot distinguish."""

from __future__ import annotations

import re

from .discovery import fragments
from .operations import numeric_types
from .tokenizer import words

_FLAGS = re.ASCII | re.I
_CREATE = re.compile(
    r"创建|新建|初始化|构造|实例化|封装成|包装成|\b(?:creat\w+|construct\w*|instantiate|initializ\w+|"
    r"make an?|wrap .{1,48} (?:as|in|into))\b", _FLAGS)
_BREAK = re.compile(r"换行|另起一行|\b(?:new ?lines?|line breaks?|end of line)\b", _FLAGS)
_INLINE = re.compile(r"(?:不|无需?|别|禁止).{0,4}换行|同一行|"
                     r"\b(?:no|without|not)\b.{0,24}\b(?:new ?line|line break)\b|same line", _FLAGS)
_MIN = re.compile(r"最小|下限|\b(?:smallest|minimum|lowest)\b", _FLAGS)
_MAX = re.compile(r"最大|上限|\b(?:largest|maximum|highest)\b", _FLAGS)
_PARSE = re.compile(r"解析|字面量|\b(?:pars\w+|literal)\b", _FLAGS)
_OPTION = re.compile(r"不抛|失败返回|可选|\b(?:optional|none|without throwing)\b", _FLAGS)
_THROW = re.compile(r"抛出?异常|\b(?:throws?|raise)\b", _FLAGS)
_ACTION = re.compile(r"\b([a-zA-Z_]+)(?:<[^()]+>)?\(")
_BITS = re.compile(r"按位(异或|或|与)|\bbitwise\s+(xor|or|and)\b", _FLAGS)


def building(query):
    return bool(_CREATE.search(query) and not re.search(
        r"构造参数|不.{0,2}(?:创建|构造)|\b(?:without|when|while) (?:creat|construct)|constructor parameters",
        query, _FLAGS))


def contrast(query):
    """Return the requested and contrary operations. Silence implies neither."""
    if match := _BITS.search(query):
        op = (match[2] or {"异或": "xor", "或": "or", "与": "and"}[match[1]]).lower()
        return ("fetch" + op,), ()
    if _INLINE.search(query):
        return ("write", "print"), ("writeln", "println")
    if _BREAK.search(query):
        return ("writeln", "println"), ("write", "print")
    low, high = _MIN.search(query), _MAX.search(query)
    if bool(low) != bool(high):
        return (("getmin",), ("getmax",)) if low else (("getmax",), ("getmin",))
    if _PARSE.search(query):
        if _OPTION.search(query):
            return ("tryparse",), ("parse",)
        if _THROW.search(query):
            return ("parse",), ("tryparse",)
    if re.search(r"写入|写进|写出|\bwrit(?:ing|e)\b", query, _FLAGS) and not re.search(
            r"读|\bread(?:ing)?\b", query, _FLAGS):
        return ("write",), ("read",)
    return (), ()


def prefer(query, ranked, contrast_pair):
    """Within the learned pool, resolve named atomic operations or competing typed overloads."""
    wanted, opposite = contrast_pair
    if not wanted:
        return None
    numbers = numeric_types(query.lower())
    candidates = []
    for entry in ranked:
        score, record, row = entry
        # Feature 7 tests for a literal receiver. Never infer it from a short connective.
        if not opposite:
            if row[7] and record["title"].rsplit(".", 1)[-1].lower() in wanted:
                return entry
            continue
        sig = record.get("signature", "")
        if score < 0 or not sig or record["kind"] != "api-member":
            continue
        match = _ACTION.search(sig)
        if not match or (numbers and not numbers <= numeric_types(sig.lower())):
            continue
        candidates.append((match[1].lower(), entry))
    # A shared suffix pairs directional methods such as readBigEndian/writeBigEndian.
    names = {name for name, _ in candidates}
    for name, entry in candidates:
        for verb, reverse in zip(wanted, opposite, strict=True):
            if name == verb or (verb == "write" and reverse == "read" and name.startswith(verb)):
                if reverse + name[len(verb):] in names:
                    return entry
    return None


def constructor(query, ranked):
    """A requested initializer needs its own receiver or a directly supplied input type."""
    text = "".join(w.lower() for w in words(query) if w.isascii())
    for entry in ranked:
        value, record, row = entry
        if value <= 0 or not row[11] or record["kind"] != "api-member":
            continue
        owner = record["title"].split(".")[0].split("<")[0].lower()
        if owner in text:
            for signature in record.get("signatures") or [record.get("signature", "")]:
                if any(t.lower() in text for t in re.findall(r"\b[A-Z][A-Za-z0-9_]+", signature)):
                    return entry
    return ranked[0] if ranked[0][0] > 0 and ranked[0][2][11] else None


def keep_receiver(query, first, alternative):
    """Do not drop an explicit receiver fragment in favor of a global function."""
    if "." not in first.get("title", "") or "." in alternative["title"]:
        return False
    owner = first["title"].partition(".")[0].split("<")[0]
    return bool({w.lower() for w in words(query)} & fragments(owner))
