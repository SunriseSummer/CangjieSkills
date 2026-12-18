"""Weighted SQLite recall, literal fallback and Chinese question reranking."""

from __future__ import annotations

import re

from .backend import current_backend
from .catalog import normalized_selector
from .content import normalized_search_record
from .context import Context
from .intent import (
    NUMBER,
    corrections,
    supports_packages,
    unsupported_request,
)
from .models import Hit
from .query import domain_match, folded_term_present, operator_term
from .semantics import concepts
from .signals import Plan, field_evidence, fts_expression
from .support import admit, qualified_member
from .symbols import exact_declarations, reference
from .tokenizer import tokens


def recall(query, terms, args, domains, kinds):
    backend = current_backend()
    hybrid = getattr(args, "strategy", "hybrid") != "baseline"
    plan = Plan.build(query, terms, hybrid)
    # An English instruction can lack both a question mark and a known
    # concept. Keep code, qualified names and short keyword lists literal.
    if (getattr(args, "strategy", "hybrid") == "hybrid" and not plan.question
            and not kinds and not getattr(args, "all_terms", False)
            and 5 <= len(query.split()) and len(query) <= 256
            and re.fullmatch(r"[a-zA-Z0-9 -]+", query)
            and re.search(r"\b(?:a|an|the|with|to|of|in|from|for|by|into)\b", query, re.I)):
        plan.question = True
    if hybrid and unsupported_request(query):
        return [], {}, plan
    ref = reference(query) if hybrid else None
    if ref and ref.standalone:
        direct = exact_declarations(ref, domains, kinds)
        if direct:
            return [r for r, _ in direct], {r["id"]: score for r, score in direct}, plan
    if hybrid and (plan.question or ref):
        plan.concepts += tuple(corrections(query))
    expression = plan.expression()
    if not expression:
        return [], {}, plan
    candidates = backend.candidates(
        expression, domains, kinds, weighted=hybrid, limit=120 if hybrid else 48
    )
    scores = {record["id"]: score for record, score in candidates}
    records = [record for record, _ in candidates]
    if hybrid:
        extra = [ref.expression()] if ref else []
        # Restore narrow symbol hits when short names such as init, String
        # etc. occur in so many rows that the OR channel is saturated.
        for owner, member in re.findall(r"([A-Z][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)", query)[:5]:
            extra.append(f'title : ("{owner}" AND "{member}")')
        if plan.concepts:
            expanded = fts_expression(list(tokens(" ".join(plan.concepts))))
            if expanded:
                extra.append("{title symbols} : (" + expanded + ")")
        if plan.question:
            aliases = concepts(query)
            if aliases:
                extra.append(
                    "{title symbols summary} : ("
                    + fts_expression(list(tokens(" ".join(aliases))))
                    + ")"
                )
        if extra:
            for record, score in backend.candidates(
                " OR ".join(dict.fromkeys(extra)), domains, kinds, weighted=True, limit=48
            ):
                if record["id"] not in scores:
                    records.append(record)
                    scores[record["id"]] = score
        # BM25 length normalization can bury a useful package/guide overview
        # under hundreds of short members. Reserve a small independent channel.
        topics = {"guide-topic", "api-package", "example-category"}
        if kinds:
            topics &= kinds
        if plan.question and len(plan.concepts) == 1 and plan.concepts[0].isascii():
            overview_types = {"guide-topic", "api-type"}
            if kinds:
                overview_types &= kinds
            if overview_types:
                for record, score in backend.candidates(
                    fts_expression(list(plan.concepts)), domains, overview_types, weighted=True, limit=8
                ):
                    if record["id"] not in scores:
                        records.append(record)
                        scores[record["id"]] = score
        if topics and not plan.question and (len(terms) == 1 or terms[0].isascii()):
            overview = fts_expression(plan.primary[:1]) if terms[0].isascii() else expression
            for record, score in backend.candidates(overview, domains, topics, weighted=True, limit=15):
                if record["id"] not in scores:
                    records.append(record)
                    scores[record["id"]] = score
        for record in backend.exact(normalized_selector(query)):
            if not domain_match(record, domains) or (kinds and record["kind"] not in kinds):
                continue
            if record["id"] not in scores:
                records.append(record)
            scores[record["id"]] = 1000
    if hybrid and not supports_packages(query, records):
        return [], {}, plan
    return records, scores, plan


def fields_for(record):
    signatures = record.get("signatures") or [record.get("signature", "")]
    return normalized_search_record(
        record["id"], record["title"], record["summary"], record["path"], " ".join(signatures)
    )


def evidence(hit, fields, bm25):
    signal = "direct-selector" if bm25 == 1000 else f"bm25={bm25:.3f}"
    spelling = ("approximate-identifier",) if hit.approximate else ()
    hit.evidence = (signal, *spelling, *field_evidence(hit.matched_terms, fields)[:12])


def lexical_hits(records, scores, plan, terms, args):
    hits = []
    for record in records:
        fields, blob = fields_for(record)
        if args.all_terms and not all(folded_term_present(blob, x) for x in terms):
            continue
        present = tuple(x for x in plan.primary if folded_term_present(blob, x))
        rank = scores[record["id"]]
        hit = Hit(round(rank * 1_000_000), record, present)
        if getattr(args, "explain", False):
            evidence(hit, fields, rank)
        hits.append(hit)
    return hits


def question_hits(records, scores, plan, query, terms, args, matches):
    """Reward exact code anchors, distinct Han concepts and actionable examples."""
    hits = []
    anchors = [x for x in plan.primary if x.isascii()]
    operator = operator_term(query)
    context = Context.parse(query)
    aliases = concepts(query)
    domains = set(args.domain)
    ref = reference(query)
    for record in records:
        fields, blob = fields_for(record)
        if args.all_terms and not all(folded_term_present(blob, x) for x in terms):
            continue
        present = tuple(x for x in plan.primary if folded_term_present(blob, x))
        label = fields["title"] + " " + fields["id"]
        concept_matches = [
            x
            for x in plan.concepts
            if x in label
            and (
                not x.isascii()
                or folded_term_present(label, x)
                or (not NUMBER.fullmatch(x) and fields["id"].rsplit(".", 1)[-1].endswith(x))
            )
        ]
        similar = [s for s in aliases if folded_term_present(label, s)]
        if not present and not concept_matches and not similar:
            continue
        rank = scores[record["id"]]
        score = rank * 20 + 525 * len(concept_matches)
        score += context.score(query, record, fields, present)
        if any(x in fields["id"].split(".")[:-1] for x in concept_matches if x.isascii()):
            score += 120
        if any(x == fields["id"].split(".")[-1].removeprefix("prop-") for x in concept_matches):
            score += 320
            if len(plan.concepts) == 1 and record["kind"] in {"guide-topic", "api-type"}:
                score += 230
        if any(x in fields["title"] for x in concept_matches):
            score += 190
        if record.get("kind") in {"guide-leaf", "example-leaf"}:
            score += 110 * sum(folded_term_present(fields["summary"], x) for x in anchors)
        if any(x in fields["summary"] for x in plan.concepts):
            score += 80
        score += sum(65 if x in label else 34 if x in fields["summary"] else 16 for x in present)
        for anchor in anchors:
            if folded_term_present(label, anchor):
                score += 150
        hint_matches = sum(folded_term_present(label, hint) for hint in plan.hints)
        if hint_matches:
            score += 200 + 190 * min(hint_matches - 1, 2)
        if record["kind"] == "guide-topic" and (
            any(hint == fields["id"].split(".")[-1] for hint in plan.hints)
            or any(term == fields["title"] for term in present)
        ):
            score += 280
        if operator and operator in label:
            score += 480
        if anchors and any(x in fields["id"].split(".") for x in anchors):
            score += 110
        if (
            len(anchors) == 1
            and anchors[0] in fields["id"].split(".")
            and len(present) >= 2
            and anchors[0] not in {"for", "if"}
        ):
            score += 245
        if record.get("domain") == "tools" and any(x.startswith("cj") for x in anchors):
            score += 225
        if record["kind"] == "guide-leaf" and len(plan.primary) <= 4:
            if any(hint in fields["title"] for hint in plan.hints):
                score += 120
        quality = matches.get(record["id"], 0)
        if quality and record["kind"] != "api-type":
            score += 900 + 250 * quality
        elif qualified_member(query, record):
            score += 520
        if record["kind"] == "example-leaf":
            score += 180
        elif record["kind"] == "guide-leaf":
            score += 100
        if record["kind"] == "api-member" and len(anchors) >= 2:
            if all(folded_term_present(label, x) for x in anchors[:2]):
                score += 200
        if similar:
            score += min(500, 120 * len(similar))
            if domains == {"examples"} and record["kind"] == "example-leaf":
                score += 300 * sum(len(w) >= 3 and w in fields["title"] for w in similar)
        if record["kind"] == "guide-leaf" and record["id"].split(".")[0] in domains:
            score += 170
            if (
                ref
                and ref.owner
                and (
                    ref.owner.lower() in record["id"].split(".")
                    or ref.owner.lower() in fields["content"]
                )
                and ref.name.lower() in label
            ):
                score += 850
        hit = Hit(round(score), record, present, approximate=quality in (1, 2))
        if getattr(args, "explain", False):
            evidence(hit, fields, rank)
            hit.evidence += tuple(f"concept={term}" for term in concept_matches)
            hit.evidence += tuple(f"related={term}" for term in similar)
        hits.append(hit)
    hits.sort(key=lambda hit: (-hit.score, hit.record["path"]))
    if not hits:
        return []
    ordered = admit(hits, query, plan, matches, anchors, operator, aliases)
    if getattr(args, "strategy", "hybrid") == "rules":
        return ordered
    from .rerank import rerank

    return rerank(query, plan, args, ordered)
