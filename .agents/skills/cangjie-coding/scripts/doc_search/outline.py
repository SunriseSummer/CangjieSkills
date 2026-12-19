"""Keep type discovery bounded and independent of full page expansion."""

import re

from .backend import current_backend
from .brief import field_signature
from .models import Hit


def compact(declarations, owner, budget):
    """Factor repeated fluent return types without hiding parameters or changing them."""
    suffix = "): " + owner
    fluent = [s[:-len(suffix)] + ")" for s in declarations if s.endswith(suffix)]
    if len(fluent) < 2:
        return ""
    other = [s for s in declarations if not s.endswith(suffix)]
    label = f"以下方法均返回 {owner}　"
    parts = ([" · ".join(other)] if other else []) + [label + " · ".join(fluent)]
    result = "　".join(parts)
    return result if len(result) <= budget else ""


def package_outline(query: str, hit: Hit, budget: int = 540) -> str:
    """Show direct declarations on a package lookup. Do not infer imports from references."""
    record = hit.record
    if (record["kind"] != "api-package" or query != record.get("package")
            or hit.approximate or record.get("availability") == "quarantined"):
        return ""
    names = {}
    for child in current_backend().children(record["id"]):
        if child.get("availability") != "documented" or child.get("package") != query:
            continue
        if match := re.match(r"@?[A-Za-z_]\w*(?=$|[ <(])", child["title"], re.ASCII):
            names[match[0]] = None
    if not names:
        return ""
    text = "包内声明 " + " ".join(names)
    if len(text) <= budget:
        return text
    suffix = f" …（共 {len(names)} 项）"
    return text[:budget - len(suffix)].rsplit(" ", 1)[0] + suffix


def call_constraint(member):
    """Keep an explicit constraint intact. A family summary can describe one overload only."""
    signatures = member.get("signatures") or ()
    if (member["kind"] != "api-member" or member.get("availability") != "documented"
            or len(signatures) != 1 or "(" not in signatures[0]):
        return ""
    summary = member.get("summary") or ""
    if len(summary) > 96 or len(summary.splitlines()) != 1 or not re.search(r"仅在|必须|不得|不允许", summary):
        return ""
    return summary.removesuffix("。")


def type_outline(query: str, hit: Hit, budget: int = 900) -> str:
    """List direct declarations only for a verbatim type lookup in the text UI."""
    record = hit.record
    if hit.approximate or record["kind"] != "api-type" or record.get("availability") == "quarantined":
        return ""
    name = re.split(r"[<( ]", record["title"])[0]
    if query.strip() not in {name, f"{record.get('package')}.{name}"} and not (
            {"bound-type", "type-list"} & set(hit.evidence)):
        return ""
    declarations = {}
    constraints = {}
    names = []
    for child in current_backend().children(record["id"]):
        if child.get("availability") == "quarantined" or child["kind"] not in {"api-member", "api-member-index"}:
            continue
        names.append(child["title"].rsplit(".", 1)[-1].split("(")[0])
        for signature in child.get("signatures") or [child.get("signature") or names[-1]]:
            if signature in declarations:
                constraints.pop(signature, None)
            elif note := call_constraint(child):
                constraints[signature] = note
            declarations[signature] = field_signature(child, signature)
    if not declarations:
        return ""
    complete = " · ".join(declarations.values())
    # Never trade away a declaration or field modifier for a note.
    extra = sum(len(note) + 2 for note in constraints.values())
    if 0 < extra <= min(120, budget - len(complete)):
        complete = " · ".join(
            f"{text}（{constraints[sig]}）" if sig in constraints else text
            for sig, text in declarations.items()
        )
    if len(complete) > budget:
        # Restoring a field modifier must never displace a parameter list.
        complete = " · ".join(declarations)
    if len(complete) <= budget:
        return "直接成员 " + complete
    if grouped := compact(declarations, name, budget):
        return "直接成员 " + grouped
    short = " ".join(dict.fromkeys(names))
    return "直接成员名 " + short if len(short) <= budget else ""


def conditional_extension(hit: Hit) -> str:
    """A method signature alone cannot establish a constrained extension's applicability."""
    if hit.approximate or hit.record.get("kind") not in {"api-member", "api-member-index"}:
        return ""
    parent = hit.record.get("parent")
    for _ in range(2):  # Member → optional overload family → extension.
        if not parent:
            break
        matches = current_backend().exact(parent)
        if len(matches) != 1:
            break
        owner = matches[0]
        if owner["kind"] == "api-extension" and " where " in owner["title"]:
            return owner["title"]
        if owner["kind"] != "api-member-index":
            break
        parent = owner.get("parent")
    return ""


def declared_type(query: str, hits: list[Hit]) -> str:
    """A type mentioned in a package's signatures may be declared elsewhere."""
    if not hits or hits[0].record.get("kind") not in {"api-package", "api-member", "api-member-index"}:
        return ""
    package = hits[0].record.get("package")
    prefix, _, name = query.strip().strip("`").rpartition(".")
    if not package or prefix != package or not re.fullmatch(r"[A-Z]\w*", name, re.ASCII):
        return ""
    from .receiver import type_names

    backend = current_backend()
    matches = type_names(backend).get(name, ())
    if len(matches) != 1 or matches[0][1] != hits[0].record.get("domain"):
        return ""
    owners = backend.exact(matches[0][0])
    if len(owners) != 1 or owners[0].get("availability") == "quarantined":
        return ""
    owner = owners[0].get("package")
    return f"{owner}.{name}" if owner and owner != package else ""
