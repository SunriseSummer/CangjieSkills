"""Check distinct Type.member retrieval. A colliding package is an alternate match."""

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import search_docs as search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reports/symbols106.json"))
    out = parser.parse_args().output
    opts = argparse.Namespace(
        domain=[], kind=[], all_terms=False, strategy="hybrid", max_results=5, explain=False
    )
    catalog = defaultdict(set)
    db = search.current_backend().connection()
    for doc, title in db.execute("""SELECT id,title FROM documents
            WHERE kind IN ('api-member','api-member-index') AND availability!='quarantined'"""):
        m = re.fullmatch(r"([A-Z][A-Za-z0-9_]*)(?:<[^.]*>)?\.([A-Za-z_][A-Za-z0-9_]*)", title)
        if m:
            catalog[".".join(m.groups())].add(doc)
    misses, hit1, hit5 = [], 0, 0
    for q, relevant in sorted(catalog.items()):
        hits = search.manifest_hits(q, search.routing_terms_for(q), opts, limit=None)
        ids = [h.record["id"] for h in search.compact_routing_hits(hits, q, 5)]
        if ids and ids[0] in relevant:
            hit1 += 1
        else:
            misses.append(dict(query=q, expected=sorted(relevant), returned=ids))
        hit5 += int(bool(set(ids) & relevant))
    summary = dict(queries=len(catalog), hit1=hit1, hit5=hit5)
    print(summary)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(dict(summary=summary, top1_misses=misses), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return int(not catalog or hit1 != len(catalog) or hit5 != len(catalog))


if __name__ == "__main__":
    sys.exit(main())
