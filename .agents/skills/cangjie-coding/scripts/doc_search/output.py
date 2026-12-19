from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import re
import sys
import time

from .brief import field_signature, reminders, snippets
from .overloads import focused_child_contracts, overload_summary, per_signature
from .constants import GENERIC_ARGUMENT_TERMS
from .content import prepare_search_content
from .models import Hit
from .outline import conditional_extension, declared_type, package_outline, type_outline
from .query import folded_term_present, query_shape_note, terms_for, with_identifier_aliases


def contract_key(hit: Hit, limit: int) -> tuple:
    """Share output only when the visible query-specific contracts agree."""
    return (
        hit.record["id"],
        tuple(output_signatures(hit, limit)),
        tuple(c["id"] for c in focused_child_contracts(hit)), tuple(hit.matched_snippets),
    )


def print_manifest(
    hits: list[Hit], query: str, terms: list[str] | None = None,
    seen: dict[tuple, str] | None = None, *, explain: bool = False, omitted: int = 0, hint: str = "",
) -> None:
    shape_note = query_shape_note(query)
    reason = hits[0].evidence if hits else ()
    bound = reason and reason[0] in {
        "exact-id", "bound-member", "inherited", "result-member", "type-list", "package-function", "package-members", "partial-members",
    }
    if shape_note and not bound:
        print(shape_note)
        print()
    if not hits:
        print(f"{query!r} → 无匹配" + (f"。{hint}" if hint else ""))
        return
    print(f"## {query}")
    if declaration := declared_type(query, hits):
        print(f"类型声明在 `{declaration}`。下列条目的所属包不代表该类型的导入路径。")
    query_terms = terms if terms is not None else terms_for(query)
    top_matched = set(hits[0].matched_terms)
    collectively_matched = {term for hit in hits for term in hit.matched_terms}
    top = hits[0].record
    top_signatures = top.get("signatures") or ([top.get("signature", "")] if top.get("signature") else [])
    generic_surface = "<t>" in str(top.get("title", "")).casefold() or any(
        re.search(r"(?:<t>|\bT\b)", str(signature)) for signature in top_signatures
    )
    abstracted_arguments = [
        term for term in query_terms
        if generic_surface and term in GENERIC_ARGUMENT_TERMS and term not in top_matched
    ]
    collectively_unmatched = [
        term for term in query_terms
        if term not in collectively_matched and term not in abstracted_arguments
    ]
    top_unmatched = [
        term for term in query_terms
        if term not in top_matched and term not in abstracted_arguments
    ]
    if abstracted_arguments:
        print(f"泛型 T 对应 {', '.join(abstracted_arguments)}")
    if reason and reason[0] == "partial-members":
        print(f"未在直接成员中找到 {', '.join(reason[1:])}。请核对拼写、扩展或继承关系。")
    if bound and omitted > 0:
        print(f"另有 {omitted} 个已匹配的声明。查看全部请加 --max-results {len(hits) + omitted}。")
    elif collectively_unmatched and not bound:
        print(f"did not match query term(s): {', '.join(collectively_unmatched)}; 请核对拼写。")
    elif top_unmatched and not bound:
        print("首条未覆盖所有词。需同页匹配用 --all-terms，独立意图分写 --query。")
    for index, hit in enumerate(hits, 1):
        record = hit.record
        record_id = str(record.get("id"))
        ready = " ordinary_use_ready" if ordinary_use_ready(hit) else ""
        print(f"{index}. {record_id}{ready}")
        if explain:
            print(f"- {record.get('kind')} L{record.get('level')} score={hit.score}")
            if hit.evidence:
                print("- evidence: " + ", ".join(hit.evidence))
        if "inherited" in hit.evidence:
            print(f"- 继承自 `{record['title'].rsplit('.', 1)[0]}`")
        if "unwrap-option" in hit.evidence:
            print("- 先解包上一项的 Option，再访问此成员。")
        if hit.approximate:
            print("- spelling_suggestion，仅提示拼写，使用前核实。")
        package = package_outline(query, hit)
        outline = package or type_outline(query, hit)
        if seen is not None:
            key = (*contract_key(hit, 4), outline)
            if key in seen:
                print(f"- 同 {seen[key]!r}")
                continue
            seen[key] = query
        if record.get("availability") == "quarantined":
            print("- quarantined，当前工具链不可用。")
        if extension := conditional_extension(hit):
            print(f"- 适用条件 `{extension}`")
        contracts = focused_child_contracts(hit)
        if record["kind"] == "api-member-index":
            # A family summary may describe only the first child. Never
            # attach it to a different signature selected for this query.
            if not contracts and record.get("availability") != "quarantined":
                print("- " + overload_summary(hit))
        else:
            # A large package's first four signatures are not representative.
            shown = [] if package and len(record.get("signatures", ())) > 4 else output_signatures(hit, limit=4)
            notes = per_signature(record, shown)
            for signature in shown:
                note = " " + notes[signature] if notes else ""
                shown_signature = field_signature(record, signature)
                print(f"- `{shown_signature.replace(chr(10), ' ')}`{note}")
            if not notes and record.get("summary"):
                print(f"- {record['summary']}")
            if reminder := reminders(record, shown):
                print(f"- {reminder}")
        if outline:
            print(f"- {outline}")
        for contract in contracts:
            print(
                f"- `{contract['signature']}` {contract['summary']} [{contract['id']}]"
            )
        for snippet in snippets(hit, explain):
            if not explain and snippet.startswith("|"):
                # Local Markdown links are navigation metadata. Leave code,
                # signatures and descriptions intact in compact text mode.
                snippet = re.sub(r"\[(\x60[^\x60]+\x60|[^\[\]]+)\]\([\w./-]+\.md\)", r"\1", snippet)
            print(f"- match: {snippet}")
        if record.get("package"):
            print(f"- package: `{record['package']}`")
        if explain and hit.evidence:
            print(f"- source: {record.get('provenance', '')}")
        print()

def output_signatures(hit: Hit, limit: int = 8) -> list[str]:
    """Return only signatures useful for this hit instead of dumping large package tables."""
    record = hit.record
    if record.get("availability") == "quarantined":
        return []
    signatures = list(record.get("signatures") or ([record.get("signature")] if record.get("signature") else []))
    if len(signatures) <= limit:
        return [str(signature) for signature in signatures]
    ranked: list[tuple[int, int, str]] = []
    for ordinal, signature in enumerate(signatures):
        text = with_identifier_aliases(str(signature)).casefold()
        coverage = sum(
            1 for term in hit.matched_terms if folded_term_present(text, term)
        )
        ranked.append((coverage, ordinal, str(signature)))
    best_coverage = max((item[0] for item in ranked), default=0)
    # An overload group contains the receiver/member name in every row.  Keep
    # only the rows that also cover the requested parameter or constraint, so
    # `sort lessThan` does not spend the response budget on key/by/plain forms.
    matched = [
        signature for coverage, _, signature in ranked
        if coverage == best_coverage and coverage > 0
    ]
    return (matched or [str(signature) for signature in signatures])[:limit]

def ordinary_use_ready(hit: Hit) -> bool:
    """Whether compact output already carries a normal-call implementation contract."""
    if hit.approximate or hit.record.get("availability") == "quarantined":
        return False
    if hit.record.get("kind") == "api-member":
        # Alias expansion may discover an equivalent operation under another
        # name. Never describe that discovery as an exact invocation.
        member = hit.record.get("title", "").rsplit(".", 1)[-1].casefold()
        if "package-function" in hit.evidence:
            member = hit.record["title"].partition("(")[0].partition("<")[0].casefold()
        return bool(
            member in hit.matched_terms and output_signatures(hit) and hit.record.get("summary")
        )
    return bool(focused_child_contracts(hit))


def hit_payload(hit: Hit) -> dict:
    # Ignore legacy provenance keys if a caller supplies an old in-memory
    # record; current provenance uses the provenance field from SQLite.
    omitted = {"source", "source_signature", "source_signatures", "signatures", "signature"}
    payload = {
        "score": hit.score,
        "matched_terms": list(hit.matched_terms),
        **{key: value for key, value in hit.record.items() if key not in omitted},
    }
    if extension := conditional_extension(hit):
        payload["conditional_extension"] = extension
    signatures = output_signatures(hit)
    if hit.record.get("signature") and len(signatures) == 1:
        payload["signature"] = signatures[0]
    elif signatures:
        payload["signatures"] = signatures
    if notes := per_signature(hit.record, signatures):
        payload["signature_summaries"] = notes
        payload["summary"] = "同名重载，按签名查看各自的说明。"
    total_signatures = len(hit.record.get("signatures") or [])
    if total_signatures > len(signatures):
        payload["signature_count"] = total_signatures
    if hit.evidence:
        payload["evidence"] = list(hit.evidence)
    if hit.matched_snippets:
        payload["matched_snippets"] = list(hit.matched_snippets)
    contracts = focused_child_contracts(hit)
    if hit.record.get("kind") == "api-member-index" and not hit.approximate:
        payload["summary"] = contracts[0]["summary"] if len(contracts) == 1 else "重载集合，按参数和返回类型选择声明。"
    if contracts:
        payload["focused_contracts"] = contracts
    if hit.approximate:
        payload["spelling_suggestion"] = True
    if ordinary_use_ready(hit):
        payload["ordinary_use_ready"] = True
    return payload

def batch_match_payload(groups: list[tuple[str, list[str], list[Hit]]]) -> list[dict]:
    """Keep query-to-hit mappings while emitting each distinct contract only once."""
    seen: dict[tuple, str] = {}
    result: list[dict] = []
    for query, _, hits in groups:
        rows: list[dict] = []
        for hit in hits:
            record_id = str(hit.record["id"])
            key = contract_key(hit, 8)
            if key in seen:
                rows.append({
                    "id": record_id,
                    "path": hit.record["path"],
                    "score": hit.score,
                    "matched_terms": list(hit.matched_terms),
                    "reused_from_query": seen[key],
                    **({"availability": "quarantined"} if hit.record.get("availability") == "quarantined" else {}),
                    **({"spelling_suggestion": True} if hit.approximate else {}),
                    **({"ordinary_use_ready": True} if ordinary_use_ready(hit) else {}),
                    **({"evidence": list(hit.evidence)} if hit.evidence else {}),
                })
            else:
                seen[key] = query
                rows.append(hit_payload(hit))
        if declaration := declared_type(query, hits):
            rows[0]["type_declared_as"] = declaration
        result.append({"query": query, "results": rows})
    return result

def rendered(function, *args, **kwargs) -> str:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        function(*args, **kwargs)
    return buffer.getvalue()

def append_trace(args: argparse.Namespace, event: dict, started: float) -> None:
    if args.trace_file is None:
        return
    path = args.trace_file.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "schema": 1,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "argv": sys.argv[1:],
        "strategy": args.strategy,
        "domains": list(args.domain),
        "kinds": list(args.kind),
        **event,
    }
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")

def print_expansion(payload: dict, estimate: bool, explain: bool = False) -> None:
    roots = ", ".join(str(item["id"]) for item in payload["roots"])
    stats = payload["stats"]
    print(
        f"Resolved {payload['view']} subtree for {roots}: "
        f"{stats['pages']} page(s), {stats['characters']} character(s)."
    )
    for warning in payload.get("warnings", []):
        print(f"Warning: {warning}")
    if estimate:
        for page in payload["pages"]:
            print(
                f"- {page['id']} [{page['kind']} distance={page['distance']}] "
                f"{page['characters']} chars"
            )
        return
    for page in payload["pages"]:
        print(f"\n===== {page['id']} · revision {page['revision']} =====")
        if explain and page.get("provenance"):
            print(f"Source: {page['provenance']}")
        # Machine-readable output retains the original body, provenance and sizes.
        content = page["content"] if explain else prepare_search_content(page["content"])
        print(content, end="" if content.endswith("\n") else "\n")
