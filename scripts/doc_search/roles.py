"""Resolve explicit role contrasts among the learned ranker's nearest siblings."""

import re

from .tokenizer import words

_FLAGS = re.ASCII | re.I
_EVERY = re.compile(r"所有|全部|每一个|\b(?:all|every)\b", _FLAGS)
_SINGLE = re.compile(r"单个|第一个|其中一个|不.{0,3}(?:全部|所有)|\b(?:one|single|first|not|without)\b", _FLAGS)
_OPEN = re.compile(r"左[圆花方尖大中小]?括[弧号]|开括号|\b(?:left|open(?:ing)?) (?:paren\w*|brac\w*)", _FLAGS)
_CLOSE = re.compile(r"右[圆花方尖大中小]?括[弧号]|闭括号|\b(?:right|clos(?:e|ing)) (?:paren\w*|brac\w*)", _FLAGS)
_UPPER = re.compile(r"大写|\bupper[ -]?case\b", _FLAGS)
_LOWER = re.compile(r"小写|\blower[ -]?case\b", _FLAGS)
_TEST = re.compile(r"判断|是不是|是否为?|检查|\b(?:whether|check|test if|tell if)\b", _FLAGS)
_CONVERT = re.compile(r"转换?成?|变成|\b(?:convert|turn|make)\b", _FLAGS)
_ARRAY = re.compile(r"返回.{0,10}数组|\breturns? (?:an? )?array\b", _FLAGS)
_ARGUMENT = re.compile(r"字节数组|\bbyte array\b", _FLAGS)
_BYTE = re.compile(r"\bArray<(?:Byte|UInt8)>")
_WRITE = re.compile(r"写入|写进|写到|\bwrite\b", _FLAGS)


def target(query, winner):
    """Require an unambiguous direction. A mention of both sides is not a preference."""
    left, right = bool(_OPEN.search(query)), bool(_CLOSE.search(query))
    if left != right and re.fullmatch("[lr](Paren|Brace|Bracket|Angle)", winner):
        wanted = ("l" if left else "r") + winner[1:]
        return lambda name, sig: name == wanted
    upper, lower = bool(_UPPER.search(query)), bool(_LOWER.search(query))
    if upper != lower:
        test, convert = bool(_TEST.search(query)), bool(_CONVERT.search(query))
        if test != convert:
            prefix = ("is" if test else "to") + ("upper" if upper else "lower")
            return lambda name, sig: name.lower().startswith(prefix)
    if _EVERY.search(query) and not _SINGLE.search(query) and not winner.endswith("All"):
        return lambda name, sig: name == winner + "All"
    if _ARRAY.search(query):
        return lambda name, sig: "): Array<" in sig
    if _ARGUMENT.search(query) and _WRITE.search(query):
        return lambda name, sig: bool(_BYTE.search(sig.partition(")")[0]))
    return None


def resolve(query, hits, explain):
    """Do not add candidates, override explicit names or cross a declaration boundary."""
    if len(hits) < 2 or hits[0].approximate:
        return hits
    first = hits[0].record
    if first["kind"] != "api-member" or "." not in first["title"]:
        return hits
    owner = re.split(r"[<. ]", first["title"])[0]
    winner = first["title"].rsplit(".", 1)[-1]
    check = target(query, winner)
    if not check:
        return hits
    literal = set(words(query))
    if owner not in literal or winner in literal:
        return hits
    matches = []
    for i, hit in enumerate(hits[:5]):
        r = hit.record
        if (hit.approximate or r["kind"] != "api-member" or r.get("availability") == "quarantined"
                or r.get("parent") != first.get("parent")):
            continue
        name = r["title"].rsplit(".", 1)[-1]
        if any(check(name, s) for s in r.get("signatures") or [r.get("signature", "")]):
            matches.append(i)
    if len(matches) == 1 and matches[0]:
        best = hits.pop(matches[0])
        best.score = hits[0].score + 1
        if explain:
            best.evidence += ("sibling-role",)
        hits.insert(0, best)
    return hits
