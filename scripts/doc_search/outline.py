"""Keep type discovery bounded and independent of full page expansion."""

import re

from .backend import current_backend
from .models import Hit


def type_outline(query: str, hit: Hit, budget: int = 900) -> str:
    """List direct declarations only for a verbatim type lookup in the text UI."""
    record = hit.record
    if hit.approximate or record["kind"] != "api-type" or record.get("availability") == "quarantined":
        return ""
    name = re.split(r"[<( ]", record["title"])[0]
    if query.strip() not in {name, f"{record.get('package')}.{name}"}:
        return ""
    declarations = []
    names = []
    for child in current_backend().children(record["id"]):
        if child.get("availability") == "quarantined" or child["kind"] not in {"api-member", "api-member-index"}:
            continue
        names.append(child["title"].rsplit(".", 1)[-1].split("(")[0])
        declarations.extend(child.get("signatures") or [child.get("signature") or names[-1]])
    if not declarations:
        return ""
    complete = " · ".join(dict.fromkeys(declarations))
    if len(complete) <= budget:
        return "直接成员 " + complete
    short = " ".join(dict.fromkeys(names))
    return "直接成员名 " + short if len(short) <= budget else ""
