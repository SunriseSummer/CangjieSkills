"""Bilingual operation retrieval over the live, read-only declaration index."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from functools import lru_cache

from .backend import current_backend
from .constants import BROAD_ROUTING_ROOTS
from .lexicon import TERMS
from .receiver import Ranking, score
from .signals import STOP, fts_expression
from .symbols import reference
from .tokenizer import tokens, words

_ALIASES = defaultdict(set)
for _line in TERMS:
    _word, *_variants = _line.split()
    for _variant in _variants:
        _ALIASES[_variant].add(_word)

_CHINESE = {
    term.split()[0]: tuple(t for t in term.split()[1:] if not t.isascii()) for term in TERMS
}
_LONG = {k for k in _ALIASES if not k.isascii() and len(k) > 3}
_STOP = STOP | set("are was be from me at if it my its s get want need us about given any inside specific".split())
_EXPLICIT = re.compile(r"\b(?:stdx?\.|cj\w+\b)|--[A-Za-z]", re.ASCII)
_PARTS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")


@lru_cache(maxsize=4096)
def fragments(name):
    return {p.lower() for p in _PARTS.findall(name) if p.lower() not in _STOP}


def grams(word, n):
    return (word[i : i + n] for i in range(len(word) - n + 1))


def pieces(text):
    latin, han, pairs, triples = set(), set(), set(), set()
    for token in words(text):
        if token.isascii():
            latin.add(token.lower())
            latin.update(fragments(token))
        else:
            han.update(token)
            pairs.update(grams(token, 2))
            triples.update(grams(token, 3))
    return latin - _STOP, han, pairs - _STOP, triples


def expand(latin, pairs, triples, text):
    stems = set()
    for word in latin:
        if word.endswith('ies') and len(word) > 4:
            stems.add(word[:-3] + 'y')
        elif word.endswith('s') and len(word) > 3:
            stems.add(word[:-1])
        elif word.endswith(('ing', 'ed')) and len(word) > 5:
            stem = word[:-3] if word.endswith('ing') else word[:-2]
            stems.update((stem, stem + 'e'))
    terms = latin | stems
    for word in (terms | pairs | triples) & _ALIASES.keys():
        terms.update(_ALIASES[word])
    for phrase in _LONG:
        if phrase in text:
            terms.update(_ALIASES[phrase])
    return terms


@lru_cache(maxsize=1024)
def fields(title, package, summary, signature):
    owner, sep, method = title.partition('.')
    owner = re.split(r'[<( ]', owner)[0]
    name = method.split('(')[0].split('<')[0].split() if sep else [owner]
    name = name[-1] if name else ''
    surface, han, pairs, triples = pieces(summary)
    return (
        owner if sep else '', name, fragments(owner) if sep else set(), fragments(name),
        fragments(package), surface, han, pairs, triples, expand(surface, pairs, triples, summary),
        pieces(signature)[0],
    )


def eligible(query, plan, domains):
    if not plan.question or len(query) > 256 or _EXPLICIT.search(query) or reference(query):
        return False
    return not domains or bool(domains & {'all', 'api', 'std', 'stdx'})


def features(query, plan, domains, choices=()):
    backend = current_backend()
    latin, han, pairs, triples = pieces(query)
    terms = expand(latin, pairs, triples, query)
    # A separated term such as "hash map" can correspond to one identifier.
    phrase = "".join(w.lower() for w in words(query) if w.isascii())
    hints = set(plan.hints) | set(plan.concepts)
    terms.update(t for t in hints if t.isascii() and t not in _STOP)
    if choices:
        candidates = [r for _, key in choices for r in backend.children(key)]
    else:
        title = fts_expression(sorted(terms, key=lambda x: (-len(x), x))[:20])
        # Chinese summaries use adjacent Han pairs in the existing FTS index.
        translations = {t for w in terms for phrase_zh in _CHINESE.get(w, ()) for t in tokens(phrase_zh)}
        summary = fts_expression(sorted(latin | pairs)[:30] + sorted(translations - pairs)[:18])
        expression = ' OR '.join(f'{field} : ({expr})' for field, expr in
                                 (('title', title), ('summary', summary)) if expr)
        if not expression:
            return
        candidates = [r for r, _ in backend.candidates(
            expression, domains, {'api-member', 'api-member-index'}, weighted=True, limit=56
        )]
    common = [1, int(query.isascii()), int(bool(choices)), math.log1p(len(query)),
              int(query.endswith(('?', '？'))), int(bool(re.search(
                  r'语法|示例|报错|规则|为什么|原因|例子|编译|\b(?:error|compile|example|syntax|why)\b', query, re.I)))]
    for record in candidates:
        if record['kind'] not in ('api-member', 'api-member-index') or record.get('availability') == 'quarantined':
            continue
        signature = ' '.join(record.get('signatures') or [record.get('signature', '')])[:512]
        owner, name, subject, action, package, surface, chars, bigrams, trigrams, meaning, sig = fields(
            record['title'], record.get('package', ''), record.get('summary', ''), signature)
        overlap = action & terms
        vector = [
            *common, int(bool(owner)), int(owner.lower() in latin), int(name.lower() in latin),
            int(name == 'init'), int(record['kind'] == 'api-member-index'),
            int(bool(subject & terms) and bool(overlap)), int(bool(overlap - subject)),
            int(owner.lower() in hints), int(name.lower() in hints), len(hints & action),
            int(len(owner) > 2 and owner.lower() in phrase),
            int(len(name) > 2 and name.lower() in phrase),
            int(bool(subject) and subject <= terms), int(bool(action) and action <= terms),
            int(bool(subject & terms) and bool((meaning - subject) & terms)),
            int(bool(action & terms) and bool((meaning - action) & terms)),
            int(any(t.isdigit() for t in terms & sig)), int(any(t.isdigit() for t in terms & subject)),
        ]
        for source, target in (
            (terms, subject), (terms, action), (terms, package), (terms, meaning),
            (latin, surface), (han, chars), (pairs, bigrams), (triples, trigrams),
            (latin, sig), (terms, sig), (terms, action | subject | meaning),
        ):
            count = len(source & target)
            vector.extend((math.log1p(count), count / max(1, len(target)),
                           count / max(1, len(source)), math.log1p(len(target))))
        yield record, vector


def predict(query, plan, domains, choices):
    from .discovery_model import WEIGHTS

    ranked = [(score(row, WEIGHTS), r) for r, row in features(query, plan, domains, choices)]
    pool = [r for _, r in ranked]
    ranked.sort(key=lambda pair: -pair[0])
    # Zero is the fitted outside option (no supported declaration).
    if not ranked:
        return None
    return Ranking(query, plan, ranked, source="discovery", pool=pool)


def agreement(query, domains, proposal, hits):
    """Check whether independent, unexpanded BM25 supports a proposed operation."""
    if hits and hits[0].record["kind"] not in {"guide-leaf", "example-leaf", "api-type"}:
        return None
    if re.search(r"示例|例子|用例|代码|\b(?:example|code)\b", query, re.I):
        return None
    raw = fts_expression(list(dict.fromkeys(tokens(query, split_symbols=False))))
    if not raw:
        return None
    lexical = current_backend().candidates(raw, domains, set(), weighted=False, limit=5)
    keys = [r["id"] for r, _ in lexical]
    if hits and hits[0].record["id"] in keys:
        return None
    # Require stronger agreement to override a language rule. If there is
    # no winner, any of the five independent lexical hits can break a tie.
    if hits and hits[0].record["kind"] in {"guide-leaf", "example-leaf"}:
        keys = keys[:2]
    for i, (_, record) in enumerate(proposal.ranked[:2]):
        if record["id"] in keys:
            return i
    return None


def blend(query, plan, domains, hits, local, args):
    """Give discovery a chance to fill gaps, without displacing exact answers."""
    if not eligible(query, plan, domains):
        return hits
    if hits and (hits[0].approximate or hits[0].record.get("domain") == "tools"
                 or hits[0].record["kind"] == "api-package"):
        return hits
    choices = local.choices if local else ()
    if choices and hits and hits[0].record["kind"] == "guide-leaf":
        # A named type plus a verbatim tutorial heading is a usage question.
        heading = re.sub(r"^[\d.\s]+", "", hits[0].record["title"]).strip()
        if len(heading) >= 2 and heading.casefold() in query.casefold():
            return hits
    proposal = predict(query, plan, domains, choices)
    if not proposal:
        return hits
    from . import contracts
    from .operation_ranker import refine

    current = combine(query, domains, hits, choices, args, proposal)
    current = refine(query, plan, domains, choices, proposal, current, args)
    return contracts.refine(query, plan, domains, choices, proposal, current, args)


def combine(query, domains, hits, choices, args, proposal):
    best = proposal.ranked[0][0]
    if best < -1.5 or (choices and best <= 0):
        return hits
    agreed = None if choices else agreement(query, domains, proposal, hits)
    if not hits:
        return proposal.hits(args, limit=max(5, args.max_results), prefer=agreed)

    # Exclude navigation roots before allocating slots, as in compact_routing_hits.
    hits = [h for h in hits if h.record["id"] not in BROAD_ROUTING_ROOTS] or hits
    first = hits[0]
    if first.record["kind"] == "guide-leaf" and best <= 0 and agreed is None:
        return hits
    # The tree uses an offset of 100000 and 1000 points per margin unit.
    # A weak unrelated API winner is easier to replace than a sibling or a guide.
    same = first.record.get("parent") == proposal.ranked[0][1].get("parent")
    close = len(hits) > 1 and first.score - hits[1].score < 1000
    strength = (first.score - 100000) / 1000
    api = first.record["kind"].startswith("api-")
    promote = (
        agreed is not None
        or (proposal.gap >= 1.5 and (api or bool(choices)))
        or (bool(choices) and close and proposal.gap >= 0.5)
        or (api and not choices and not same and strength < 4 and proposal.gap > 0)
        or (first.record["kind"] == "guide-leaf" and strength < 5 and proposal.gap >= 0.5)
    )
    # Only admitted questions can show alternatives below the outside option.
    floor = 0 if choices else min(0, best - 3)
    proposals = proposal.hits(args, limit=5, floor=floor, prefer=agreed)
    return interleave(hits, proposals, promote, same)


def interleave(hits, proposals, promote, same):
    """Reserve shared results before alternating routes. Do not sum different models' logits."""
    first = hits[0]
    a, b = (proposals, hits) if promote else (hits, proposals)
    common = {h.record["id"] for h in a[:5]} & {h.record["id"] for h in b[:5]}
    # A type's own members take precedence over unrelated expansion hits.
    if same and first.record["kind"] == "api-member":
        common.update(h.record["id"] for h in hits[:5] if h.record.get("parent") == first.record.get("parent"))
    merged = {}
    for i in range(5):
        for source in (a, b):
            if i < len(source):
                hit = source[i]
                key = hit.record["id"]
                if key in common or len(merged) + len(common) < 5:
                    common.discard(key)
                    merged.setdefault(key, hit)
    if list(merged) == [h.record["id"] for h in hits[:5]] and not promote:
        return hits
    base = first.score
    for i, hit in enumerate(merged.values()):
        hit.score = base + (len(merged) - i) * 1000
    return [*merged.values(), *(h for h in hits if h.record["id"] not in merged)]
