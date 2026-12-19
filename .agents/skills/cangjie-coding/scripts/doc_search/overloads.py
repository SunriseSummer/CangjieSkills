"""Present overload families without assigning an arbitrary leaf's behavior to its siblings."""

import re

from .backend import current_backend
from .content import searchable_page_content
from .models import Hit
from .query import folded_term_present, with_identifier_aliases


def overload_summary(hit: Hit, budget=740):
    signatures = dict.fromkeys(hit.record.get("signatures", []))
    prefix = f"{len(signatures)} 种签名，补充参数类型可缩小范围" if signatures else "请指定参数类型"
    shown = []
    for signature in signatures:
        if len(prefix) + sum(map(len, shown)) + len(signature) + 3 * len(shown) > budget:
            break
        shown.append(signature)
    return " · ".join([prefix, *shown] + (["…"] if len(shown) < len(signatures) else []))


def focused_child_contracts(hit: Hit, limit: int = 4) -> list[dict]:
    """Expose exact overload leaves selected by a compact overload-index hit."""
    if (hit.approximate or hit.record.get("availability") == "quarantined"
            or hit.record.get("kind") != "api-member-index" or not hit.matched_terms):
        return []
    parent_id = str(hit.record.get("id", ""))
    candidates: list[tuple[int, int, str, dict]] = []
    for record in current_backend().children(parent_id):
        if record.get("availability") == "quarantined":
            continue
        if record.get("parent") != parent_id or record.get("kind") != "api-member":
            continue
        signatures = record.get("signatures") or ([record.get("signature", "")] if record.get("signature") else [])
        text = with_identifier_aliases(
            " ".join((str(record.get("title", "")), " ".join(signatures)))
        ).casefold()
        coverage = sum(
            1 for term in hit.matched_terms if folded_term_present(text, term)
        )
        candidates.append((coverage, -int(record.get("level", 99)), str(record.get("path", "")), record))
    if not candidates:
        return []
    best_coverage = max(item[0] for item in candidates)
    # Method and receiver can occur in every sibling. They do not
    # distinguish a contract, even if there are two matched terms.
    if best_coverage < 2 or all(item[0] == best_coverage for item in candidates):
        return []
    selected = sorted(
        (item for item in candidates if item[0] == best_coverage),
        key=lambda item: (-item[0], item[2]),
    )[:limit]
    contracts: list[dict] = []
    for _, _, _, record in selected:
        signatures = record.get("signatures") or ([record.get("signature", "")] if record.get("signature") else [])
        contracts.append({
            "id": record["id"],
            "signature": str(signatures[0]) if signatures else "",
            "summary": str(record.get("summary", "")),
            "path": str(record.get("path", "")),
        })
    return contracts


_SIGNATURE = re.compile(r"^\x60{3}cangjie role=signature\n(.*?)^\x60{3}\n\n([^\n]+)", re.S | re.M)


def per_signature(record, shown):
    """A generated first-overload description does not apply to the entire page."""
    if record["kind"] != "api-member" or len(record.get("signatures") or ()) < 2 or not shown:
        return {}
    descriptions = {}
    for signature, summary in _SIGNATURE.findall(searchable_page_content(record["path"])):
        key = " ".join(re.sub(r"\b(?:public|func)\s+", "", signature).split())
        if descriptions.setdefault(key, summary) != summary:
            return {}
    # Preserve edited page-wide advice and identical summaries. Never join
    # by position: compact signatures may have been reordered or filtered.
    if (len(set(descriptions.values())) < 2 or record.get("summary") not in descriptions.values()
            or not all(s in descriptions for s in shown)):
        return {}
    return {s: descriptions[s] for s in shown}
