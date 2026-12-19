from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

from edition import CANGJIE

from .backend import configure_backend, current_backend, load_pages, load_records
from .bindings import retry_hint
from .catalog import build_catalog, normalized_selector
from .constants import DEFAULT_MAX_CHARS, DEFAULT_MAX_PAGES
from .expansion import (
    enforce_expansion_limits,
    expand_records,
    expansion_payload,
    keep_bounded_roots,
)
from .output import (
    append_trace,
    batch_match_payload,
    ordinary_use_ready,
    print_expansion,
    print_manifest,
    rendered,
)
from .query import routing_terms_for
from .ranking import compact_routing_hits, manifest_hits
from .resolve import resolve_query_batch_tolerant
from .signals import STOP, Plan
from .sqlite_backend import SQLiteBackend
from .tokenizer import words


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"Search the Cangjie {CANGJIE} SQLite knowledge base.")
    parser.add_argument(
        "--strategy",
        choices=("baseline", "rules", "hybrid"),
        default="hybrid",
        help="BM25, rules only, or rules with offline learned ranking (default)",
    )
    parser.add_argument("--db", type=Path, help=f"Use an alternate {CANGJIE} knowledge.sqlite3")
    parser.add_argument("--explain", action="store_true", help="Show ranking evidence")
    parser.add_argument("query", nargs="*", help="Words, qualified symbol, or subtree name")
    parser.add_argument(
        "--query",
        dest="batch_queries",
        action="append",
        default=[],
        help="Independent compact query; repeat to batch several lookups in one process",
    )
    parser.add_argument(
        "--domain",
        action="append",
        default=[],
        help="language/std/stdx/tools/api/examples/all; repeatable",
    )
    parser.add_argument("--kind", action="append", default=[], help="Filter manifest kind; repeatable")
    parser.add_argument("--max-results", type=int, default=3, help="Maximum results, 1-30 (default: 3)")
    parser.add_argument("--all-terms", action="store_true", help="Require all query terms")
    parser.add_argument(
        "--view",
        choices=("matches", "indexes", "leaves"),
        default="matches",
        help="matches: compact search results; indexes/leaves: full pages in a resolved subtree",
    )
    parser.add_argument(
        "--node",
        action="append",
        default=[],
        help="Exact document ID or path to expand; repeat to combine subtrees",
    )
    parser.add_argument("--depth", type=int, help="Maximum descendant distance for subtree expansion")
    parser.add_argument(
        "--estimate",
        action="store_true",
        help="With --view indexes/leaves, size expansion without page bodies",
    )
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="Expansion page limit")
    parser.add_argument(
        "--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="Expansion character limit"
    )
    parser.add_argument(
        "--force", action="store_true", help="Allow an expansion beyond page/character limits"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    parser.add_argument(
        "--trace-file",
        type=Path,
        help="Append one machine-readable JSONL audit record for this invocation",
    )
    return parser.parse_args()


def batch_guidance(groups):
    """Count distinct, usable top results without certifying the whole batch."""
    ready = {
        hits[0].record["id"] for _, _, hits in groups
        if hits and "partial-members" not in hits[0].evidence and ordinary_use_ready(hits[0])
    }
    if len(ready) < 2:
        return ""
    misses = sum(not hits for _, _, hits in groups)
    gaps = f"，{misses} 个问题无匹配" if misses else ""
    return f"本批首位有 {len(ready)} 项可据签名调用{gaps}。开发时先编辑已确认部分，构建后按诊断补查。"


def main() -> int:
    started = time.perf_counter()
    args = parse_args()
    if args.db is not None:
        configure_backend(SQLiteBackend(current_backend().skill_root, args.db))
    if not 1 <= args.max_results <= 30:
        raise SystemExit("--max-results must be between 1 and 30")
    if args.depth is not None and args.depth < 0:
        raise SystemExit("--depth must be zero or greater")
    if args.max_pages < 1:
        raise SystemExit("--max-pages must be at least 1")
    if args.max_chars < 1:
        raise SystemExit("--max-chars must be at least 1")
    positional_query = " ".join(args.query).strip()
    queries = ([positional_query] if positional_query else []) + [
        item.strip() for item in args.batch_queries if item.strip()
    ]
    if args.trace_file:
        trace = args.trace_file.expanduser().resolve()
        for db in {current_backend().database, current_backend().skill_root / "references/knowledge.sqlite3"}:
            if trace == db.resolve() or (trace.exists() and db.exists() and trace.samefile(db)):
                raise SystemExit("--trace-file must not refer to the knowledge database")
    try:
        if any(len(item) > 2000 or len(routing_terms_for(item)) > 80 for item in queries):
            raise ValueError("query too long; repeat --query for independent intents")
        if args.view == "matches" and args.node:
            raise ValueError("--node requires --view indexes or --view leaves")
        if args.view == "matches" and (args.depth is not None or args.estimate or args.force):
            raise ValueError("--depth, --estimate and --force require a subtree --view mode")
        if args.view == "matches" and not queries:
            raise ValueError("query must contain at least one word")
        if args.view != "matches":
            records = None
            if not queries and not args.domain and not args.kind:
                records = current_backend().subtrees([normalized_selector(s) for s in args.node])
            catalog = build_catalog(records if records is not None else load_records())
            roots, warnings = resolve_query_batch_tolerant(queries, catalog, args)
            roots, policy_warnings = keep_bounded_roots(roots, catalog, args)
            warnings.extend(policy_warnings)
            selected = expand_records(roots, catalog, args.view, args.depth)
            pages = load_pages(selected, include_content=not args.estimate)
            enforce_expansion_limits(pages, args)
            payload = expansion_payload(args.view, roots, pages, args.estimate, warnings)
            output = (
                json.dumps(payload, ensure_ascii=False, indent=2)
                if args.json
                else rendered(print_expansion, payload, args.estimate, args.explain)
            )
            sys.stdout.write(output + ("" if output.endswith("\n") else "\n"))
            append_trace(
                args,
                {
                    "mode": args.view,
                    "queries": queries,
                    "result_count": len(payload["pages"]),
                    "result_ids": [item["id"] for item in payload["pages"]],
                    "content_characters": payload["stats"]["characters"],
                    "response_characters": len(output),
                    "warnings": warnings,
                },
                started,
            )
        else:
            groups = []
            outputs = []
            seen_documents: dict[tuple, str] | None = {} if len(queries) > 1 else None
            for item in queries:
                item_terms = routing_terms_for(item)
                # Emoji-only and unsupported inputs are empty matches, never
                # grounds for dropping valid sibling questions from a batch.
                hits = manifest_hits(item, item_terms, args, limit=None) if item_terms else []
                if args.strategy == "baseline":
                    item_hits = hits[: args.max_results]
                else:
                    item_hits = compact_routing_hits(hits, item, args.max_results)
                if Plan.build(item, item_terms, True).question:
                    # Ordinary words in prose are not misspelled identifiers.
                    # Keep explicit code anchors for the coverage warning.
                    anchors = {
                        w.lower() for w in words(item)
                        if w.isascii() and any(c.isupper() or c.isdigit() or c == "_" for c in w)
                    }
                    item_terms = [x for x in item_terms if x in anchors and x not in STOP]
                groups.append((item, item_terms, item_hits))
                if not args.json:
                    suggest = not item_hits and args.strategy == "hybrid" and not (args.all_terms or args.domain or args.kind)
                    outputs.append(
                        rendered(print_manifest, item_hits, item, item_terms, seen_documents,
                                 explain=args.explain, omitted=len(hits) - len(item_hits),
                                 hint=retry_hint(item) if suggest else "")
                    )
            if args.json:
                result = batch_match_payload(groups)
                output = json.dumps(
                    result[0]["results"] if len(result) == 1 else {"queries": result},
                    ensure_ascii=False,
                    indent=2,
                )
            else:
                if len(groups) > 1 and not args.explain and args.strategy == "hybrid":
                    guide = batch_guidance(groups)
                    if guide:
                        outputs.append(guide)
                output = "\n".join(part.rstrip() for part in outputs) + "\n"
            sys.stdout.write(output + ("" if output.endswith("\n") else "\n"))
            append_trace(
                args,
                {
                    "mode": "matches",
                    "queries": queries,
                    "result_count": sum(len(item_hits) for _, _, item_hits in groups),
                    "result_ids": [
                        str(hit.record["id"]) for _, _, item_hits in groups for hit in item_hits
                    ],
                    "response_characters": len(output),
                },
                started,
            )
    except (ValueError, sqlite3.Error, OSError) as exc:
        if not isinstance(exc, OSError):
            append_trace(args, {"mode": args.view, "queries": queries, "error": str(exc)}, started)
        raise SystemExit(str(exc)) from exc
    finally:
        current_backend().close()
    return 0
