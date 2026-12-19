"""Project actionable clauses shared by the displayed signatures into compact text."""

import re

from .content import searchable_page_content

_DECL = re.compile(r"^```cangjie role=signature\n(.*?)^```\n", re.M | re.S)
_NOTE = re.compile(r"^> - (.+)$", re.M)
_SWITCH = re.compile(r"^- (\w+)!: Bool - (.+)$", re.M)
_EXCEPTION = re.compile(r"^- (\w+(?:Exception|Error)) - ", re.M)


def field_signature(record, signature):
    """Restore let/var stripped by the catalog only when a sole declaration proves it."""
    if (record.get("kind") != "api-member" or record.get("availability") != "documented"
            or not record.get("path") or not re.match(r"\w+: ", signature)):
        return signature
    raw = _DECL.findall(searchable_page_content(record["path"]))
    if len(raw) == 1:
        for prefix in ("let ", "var "):
            if raw[0].strip() == "public " + prefix + signature:
                return prefix + signature
    return signature


def clauses(section):
    """Do not infer an exception or default value from a code example."""
    text = section.partition("```")[0]
    contract = re.split(r"(?m)^#{2,3} 契约\s*$", text, maxsplit=1)
    if len(contract) != 2:
        return []
    body = contract[1]
    notes = _NOTE.findall(body)
    notes.extend(f"{key} — {explanation}" for key, explanation in _SWITCH.findall(body))
    errors = _EXCEPTION.findall(body.partition("异常：")[2])
    if errors:
        notes.append("可能抛出 " + "、".join(dict.fromkeys(errors)))
    return notes


def reminders(record, shown, budget=120):
    if (record["kind"] != "api-member" or record.get("availability") != "documented"
            or not shown or not record.get("path")):
        return ""
    content = searchable_page_content(record["path"])
    sections = _DECL.split(content)
    candidates = []
    for raw, section in zip(sections[1::2], sections[2::2], strict=True):
        signature = " ".join(re.sub(r"\b(?:public|func|prop)\s+", "", raw).split())
        if signature in shown:
            candidates.append((signature, clauses(section)))
    if {k for k, _ in candidates} != set(shown):
        return ""
    # Intersect clauses across overloads, including duplicate signatures.
    notes = []
    for note in candidates[0][1]:
        if note in record.get("summary", "") or note in notes or any(note not in c for _, c in candidates[1:]):
            continue
        if len(" ".join([*notes, note])) <= budget:
            notes.append(note)
    return " ".join(notes)


def snippets(hit, explain):
    if explain:
        return hit.matched_snippets
    record = hit.record
    duplicate = {record.get("summary"), "# " + record.get("title", "")}
    return [s for s in hit.matched_snippets if s not in duplicate and not (
        record["kind"] == "api-member" and s.startswith("public ") and
        re.sub(r"\b(?:public|func|prop)\s+", "", s) in record.get("signatures", ()))]
