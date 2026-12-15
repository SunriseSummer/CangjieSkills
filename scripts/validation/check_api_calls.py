"""Synthesize non-executed Cangjie call sites from SQLite signature blocks."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from knowledge import DEFAULT_DB, connect

MACRO_FIXTURE = Path(__file__).resolve().parents[2] / "tests/api_calls/macros.cj"
PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}
FENCE = re.compile(r"^```cangjie[^\n]*role=signature[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
TYPE = re.compile(r"[A-Za-z_0-9, .()<>?&\-]+")
OP = {"+", "-", "*", "/", "%", "**", "==", "!=", "<", ">", "<=", ">=", "&", "|", "^", "<<", ">>"}
EXTRA = {
    "std.net": ["std.fs"],
    "std.io": ["std.fs"],
    "std.env": ["std.fs"],
    "std.runtime": ["std.fs"],
    "std.process": ["std.fs"],
    "std.math.numeric": ["std.math", "std.random"],
    "std.unittest.diff": ["std.unittest.common"],
    "stdx.encoding.json.stream": ["std.math.numeric"],
    "stdx.net.http": ["std.net", "stdx.crypto.x509", "stdx.net.tls", "stdx.encoding.url", "stdx.log"],
    "stdx.net.tls": [
        "std.net",
        "stdx.crypto.x509.X509Certificate",
        "stdx.crypto.x509.PrivateKey",
        "stdx.crypto.x509.DHParameters",
        "stdx.crypto.digest.HashType",
    ],
    "stdx.crypto.x509": ["stdx.crypto.keys", "std.crypto.cipher"],
    "stdx.crypto.keys": [
        "std.crypto.cipher",
        "std.crypto.digest",
        "stdx.crypto.x509",
        "std.math.numeric",
    ],
    "stdx.crypto.crypto": ["std.crypto.cipher"],
    "stdx.crypto.digest": ["std.crypto.digest"],
    "stdx.logger": ["stdx.log"],
    "stdx.encoding.json": ["stdx.serialization.serialization"],
    "stdx.unittest.data": ["std.unittest"],
    "std.unittest": ["std.unittest.common", "std.random", "std.fs"],
    "std.unittest.mock": ["std.unittest", "std.unittest.common"],
    "std.unittest.prop_test": ["std.unittest", "std.unittest.common", "std.random"],
}
# Also support schema v3 snapshots taken before availability was added.
LEGACY_QUARANTINE = {
    "std.unittest.class.testpackage.enableoptimizedmockforbench",
    "std.unittest.struct.keyoptimizemocksforbench.prop-name",
    "std.unittest.struct.keyoptimizemocksforbench.prop-optimizemocksforbench",
    "stdx.unittest.data.class.serializableprovider.prop-isinfinite",
}


@dataclass
class Case:
    doc: str
    number: int
    signature: str
    code: str = ""
    skip: str = ""
    error: str = ""
    context: str = ""

    def source(self, i):
        """Render one physical line per declaration for exact diagnostic mapping."""
        name = f"probe{i}"
        method = f"func {name}{self.code}"
        if not self.context:
            return method
        if self.context == "macro":
            raise ValueError("macro probes use a separate fixture")
        if self.context == "unsafe":
            return f"unsafe {method}"
        if self.context == "visitor":
            return f"abstract class Probe{i} <: Visitor {{ protected override func visit{self.code} }}"
        if self.context == "pretty_constructor":
            body = self.code.replace(": PrettyPrinter { PrettyPrinter(", " { super(")
            return f"abstract class Probe{i} <: PrettyPrinter {{ init{body} }}"
        if self.context == "constructor":
            return f"abstract class Probe{i} <: {self.code} {{ init() {{ super() }} }}"
        return f"extend {self.context} {{ {method} }}"


def split_params(src):
    """Split at top-level commas, respecting function arrows and literal defaults."""
    if not src.strip():
        return []
    stack, parts = [], []
    start = 0
    quote = None
    escaped = False
    for i, ch in enumerate(src):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch in "(<[{":
            stack.append(PAIRS[ch])
        elif ch in ")]}>" and not (ch == ">" and i and src[i - 1] in "-="):
            if not stack or stack.pop() != ch:
                raise ValueError("complex defaults")
        elif ch == "," and not stack:
            parts.append(src[start:i].strip())
            start = i + 1
    if stack or quote:
        raise ValueError("complex defaults")
    parts.append(src[start:].strip())
    return parts


def parameter(arg):
    """Accept named, positional, primary-constructor and type-only parameters."""
    arg = re.sub(r"^(?:(?:private|public|protected) )?(?:let|var) +", "", arg)
    match = re.fullmatch(rf"({IDENT}|`{IDENT}`)\s*(!)?\s*:\s*([^=]+)(?:=.*)?", arg)
    if match:
        return match.groups()
    if re.match(r"^(?:[A-Z]|\()", arg) and TYPE.fullmatch(arg):
        return "", None, arg
    raise ValueError("unsupported parameter")


def concrete(typ):
    # Only types may come from documentation. Never copy default values or code.
    if not TYPE.fullmatch(typ) or "--" in typ:
        raise ValueError("unsupported type")
    return re.sub(r"\b(?:[A-Z]|T[0-9]+|TRet|TArg)\b", "Int64", typ)


def expression(sig, owner, enum):
    if owner and (not TYPE.fullmatch(owner) or "--" in owner):
        raise ValueError("unsupported receiver")
    if re.search(r"\b(?:unsafe|protected|private|macro|foreign)\b", sig.partition("(")[0]):
        raise ValueError("restricted declaration")
    if re.search(r"\b(?:This|Self)\b", sig):
        raise ValueError("dependent return")
    static = "static" in sig.split()
    mutable = "mut func" in sig
    sig = re.sub(r"^(?:(?:public|static|open|override|mut|abstract|const|operator|redef) )+", "", sig)
    sig = sig.split(" where ")[0].strip()
    prefix = owner + "." if static else "recv." if owner else ""
    params = [] if static or not owner else [f"recv: {owner}"]
    alias = re.fullmatch(rf"type ({IDENT}) = (.+)", sig)
    if alias:
        name, typ = alias.groups()
        return f"(v: {name}): {concrete(typ)} {{ v }}"
    # Infer only literal types. Never emit the initializer from manuscript data.
    const = re.fullmatch(rf"(?:let|var) ({IDENT}) = (.+)", sig)
    if const:
        key, value = const.groups()
        if value in {"false", "true"}:
            sig = key + ": Bool"
        elif re.fullmatch(r'"[^"]*"', value):
            sig = key + ": String"
        elif value == "WriteConfig.compact":
            sig = key + ": WriteConfig"
    if enum and re.fullmatch(IDENT, sig):
        return f"(): {owner} {{ {owner}.{sig} }}"
    field = re.fullmatch(rf"(?:(?:prop|let|var) )?({IDENT})!?\s*:\s*([^=]+)(?:=.*)?", sig)
    if field:
        name, typ = field.groups()
        result = concrete(typ.strip())
        expr = prefix + name
    else:
        call = re.fullmatch(
            rf"(?:func )?({IDENT}|\[\]|\(\)|[+\-*/%<>=!&|^]+)(?:<([A-Za-z0-9<>, ]+)>)?\s*\((.*?)\)\s*(?::\s*(.+))?",
            sig,
        )
        if not call:
            raise ValueError("unsupported declaration")
        name, generic, arguments, result = call.groups()
        variant = enum and not result and name[0].isupper()
        if owner and name == owner.partition("<")[0]:
            name = "init"
        if name == "init" or variant:
            params, result = [], owner
        elif not result:
            if not sig.startswith("func "):
                raise ValueError("missing return type")
            result = "Unit"
        result = concrete(result)
        args = []
        for i, arg in enumerate(split_params(arguments)):
            key, named, typ = parameter(arg)
            params.append(f"arg{i}: {concrete(typ.strip())}")
            args.append((key + ": " if named else "") + f"arg{i}")
        values = ", ".join(args)
        if name == "init":
            expr = f"{owner}({values})"
        elif variant:
            expr = f"{owner}.{name}({values})"
        elif name == "()":
            expr = f"recv({values})"
        elif name in {"!", "-"} and not args:
            expr = f"{name}recv"
        elif name == "[]":
            if len(args) == 2 and args[1].startswith("value: "):
                expr = "recv[arg0] = arg1"
            else:
                expr = f"recv[{values}]"
        elif name in OP and len(args) == 1:
            expr = f"recv {name} {values}"
        elif re.fullmatch(IDENT, name):
            types = "<" + concrete(generic) + ">" if generic else ""
            expr = f"{prefix}{name}{types}({values})"
        else:
            raise ValueError("unsupported operator")
    if mutable:
        params[0] = params[0].replace("recv: ", "initial: ")
        expr = "var recv = initial; " + expr
    return f"({', '.join(params)}): {result} {{ {expr} }}"


def instantiate(pkg, title, owner, sig):
    """Choose inhabited type witnesses for bounded parameters and literal declarations."""
    if pkg == "std.unittest.mock":
        if sig.startswith(("public func mock<", "public func spy<")):
            sig = re.sub(r"\bT\b", "ProbeObject", sig)
        owner = owner.replace("<A>", "<ActionSelector>")
        sig = re.sub(r"\bA\b", "ActionSelector", sig)
        if "where T <: Object" in sig:
            sig = re.sub(r"\bT\b", "ArrayList<Int64>", sig)
    if pkg == "std.io":
        witness = "File" if "Resource" in title else "ByteBuffer"
        if "func write" not in sig:
            sig = re.sub(r"\bT\b", witness, sig)
        owner = owner.replace("<T>", f"<{witness}>")
    if pkg in {"std.sync", "std.ref"} and owner.startswith(
        ("AtomicReference", "AtomicOptionReference", "WeakRef")
    ):
        owner = owner.replace("<T>", "<ArrayList<Int64>>")
        sig = re.sub(r"\bT\b", "ArrayList<Int64>", sig)
    if owner in {
        "DataProvider",
        "DataStrategy",
        "AssertPrintable",
        "KeyFor",
        "SerializableProvider",
        "JsonStrategy",
        "CsvStrategy",
    }:
        owner += "<Int64>"
    if owner == "TextReporter<PP>":
        owner = "TextReporter<PrettyPrinter>"
        sig = re.sub(r"\bPP\b", "PrettyPrinter", sig)
    if sig.startswith("public func isNearExpansion"):
        sig = re.sub(r"\b(?:CT|D)\b", "Float64", sig)
    if pkg.startswith("std.unittest"):
        sig = re.sub(r"\bPP\b", "PrettyPrintable", sig)
        sig = re.sub(r"\bCT\b", "Int64", sig)
        owner = re.sub(r"\bCT\b", "Int64", owner)
    if "PrettyPrintable" in title:
        owner = owner.replace("<T>", "<PrettyPrintable>")
    if "P <: DataStrategyProcessor<Unit>" in sig:
        sig = re.sub(r"\bP\b", "DataStrategyProcessor<Unit>", sig)
    if "BenchInputProvider" in sig and " where " in sig:
        sig = re.sub(r"\bU\b", "ImmutableInputProvider<Int64>", sig)
    if owner == "BenchInputProvider":
        owner = "BenchInputProvider<Int64>"
    if pkg == "std.crypto.digest":
        sig = re.sub(r"\bT\b", "Digest", sig)
    if "T <: Annotation" in sig:
        sig = re.sub(r"\bT\b", "Annotation", sig)
    if "where T <: Iterable<R>" in sig:
        sig = re.sub(r"\bT\b", "Array<Int64>", sig)
    owner = concrete(owner) if owner else ""
    return owner, sig


def synthesize(case, pkg, parent, section):
    """Build a typed expression in its required context without embedding example code."""
    title = parent["title"] if parent["kind"] != "api-package" else ""
    ext = re.search(r"适用扩展：\[(extend[^\]]+)\]", section)
    if ext:
        title = ext[1]
    owner = re.sub(r"^extend(?:\s*<[^>]+>)?\s+", "", title)
    owner = re.split(r"\s*<:|\s+where\s+", owner)[0].strip()
    sig = case.signature
    if owner and (not TYPE.fullmatch(owner) or "--" in owner):
        raise ValueError("unsupported receiver")
    if owner == "Serializable":
        owner = "Serializable<T>"
    if (
        not ext
        and ".interface." in parent["id"]
        and "static" in sig.split()
        and parent["kind"] == "api-type"
    ):
        # Static requirements must be called on a type parameter, not an interface.
        constraint = re.sub(r"\bT\b", "Receiver", owner)
        code = expression(re.sub(r"\bT\b", "Receiver", sig), "Receiver", False)
        case.code = "<Receiver>" + code.replace(" { ", f" where Receiver <: {constraint} {{ ")
        return
    if owner.startswith("Iterator<") and re.fullmatch(r"(?:public )?init\(\)", sig):
        case.context = "constructor"
        case.code = concrete(owner)
        return
    if sig.startswith("@"):
        if not re.fullmatch("@" + IDENT, sig) or not case.doc.endswith(".macro." + sig[1:].lower()):
            raise ValueError("unexpected macro declaration")
        case.context = "macro"
        return
    if "unsafe" in sig.partition("(")[0].split():
        case.context = "unsafe"
        sig = sig.replace("unsafe ", "", 1)
    if owner == "PrettyPrinter" and sig.startswith("public PrettyPrinter("):
        case.context = "pretty_constructor"
        case.code = expression(sig, owner, False)
        return
    owner, sig = instantiate(pkg, title, owner, sig)
    if sig.startswith("protected "):
        code = expression(sig.removeprefix("protected "), owner, False)
        code = re.sub(r"^\(recv: " + re.escape(owner) + r"(?:, )?", "(", code)
        if owner == "Visitor" and "func visit(" in sig:
            case.context = "visitor"
            case.code = code.replace("recv.", "super.")
        else:
            case.context = owner
            case.code = code.replace("recv.", "this.")
    else:
        case.code = expression(sig, owner, ".enum." in parent["id"])


def compile_macros(cases):
    """Expand only reviewed, checked-in macro invocations, never database source."""
    source = MACRO_FIXTURE.read_text(encoding="utf-8")
    # The fixture deliberately keeps each macro identifier on one line.
    uses = {}
    for line in source.splitlines():
        for name in re.findall(r"@[a-zA-Z_][a-zA-Z_0-9]*", line.split("//", 1)[0]):
            uses.setdefault(name, line.strip())
    for case in cases:
        if case.signature not in uses:
            raise ValueError(f"macro missing from expansion fixture: {case.signature}")
        case.code = uses[case.signature]
    with tempfile.TemporaryDirectory(prefix="cjmacro-") as tmp:
        Path(tmp, "macros.cj").write_text(source, encoding="utf-8")
        cmd = ["cjc", "--test", "--output-type=staticlib", "--diagnostic-format=noColor", "macros.cj"]
        proc = subprocess.run(
            cmd, check=False, cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=120
        )
        if proc.returncode or not Path(tmp, "macro_probes.cjo").is_file():
            for case in cases:
                case.error = f"macro fixture failed: {proc.stderr[:1000]}"


def generate(db, stdx, packages):
    status = (
        "availability"
        if any(r[1] == "availability" for r in db.execute("PRAGMA table_info(documents)"))
        else "NULL AS availability"
    )
    docs = {
        r["id"]: r
        for r in db.execute(
            f"SELECT id,kind,title,parent_id,package,body,{status} FROM documents "
            "WHERE kind LIKE 'api-%' ORDER BY id"
        )
    }
    by_pkg = defaultdict(list)
    for row in docs.values():
        pkg = row["package"]
        if row["kind"] != "api-member" or (packages and pkg not in packages):
            continue
        if not re.fullmatch(r"stdx?(?:\.[a-zA-Z0-9_]+)+", pkg):
            raise ValueError(f"unexpected package {pkg!r}")
        parent = docs[row["parent_id"]]
        if parent["kind"] == "api-member-index":
            parent = docs[parent["parent_id"]]
        body = row["body"]
        found = list(FENCE.finditer(body))
        if not found:
            raise ValueError(f"no signature in {row['id']}")
        for i, match in enumerate(found, 1):
            case = Case(row["id"], i, " ".join(match[1].split()))
            by_pkg[pkg].append(case)
            try:
                if row["availability"] == "quarantined" or (
                    row["availability"] is None and case.doc in LEGACY_QUARANTINE
                ):
                    raise ValueError("quarantined: unavailable on Linux x64 1.0.6")
                if pkg.startswith("stdx.") and not stdx:
                    raise ValueError("no stdx path")
                section = body
                if len(found) > 1:
                    section = body[body.rfind("\n## ", 0, match.start()) : match.start()]
                synthesize(case, pkg, parent, section)
            except ValueError as exc:
                case.skip = str(exc)
    return by_pkg


def compile_package(pkg, cases, stdx):
    imports = {pkg, "std.collection", "std.time", "std.io", *EXTRA.get(pkg, [])} - {"std.core"}
    header = [
        "package cjprobe",
        *(
            f"import {name}" if name.rsplit(".", 1)[-1][0].isupper() else f"import {name}.*"
            for name in sorted(imports)
        ),
    ]
    if pkg == "std.unittest.mock":
        header.append("open class ProbeObject { public open func read(): Int64 { 1 } }")
    pending = [c for c in cases if c.code and c.context != "macro"]
    while pending:
        lines = header + [c.source(i) for i, c in enumerate(pending)]
        with tempfile.TemporaryDirectory(prefix="cjprobe-") as tmp:
            Path(tmp, "probe.cj").write_text("\n".join(lines) + "\n", encoding="utf-8")
            cmd = [
                "cjc",
                "--output-type=staticlib",
                "--diagnostic-format=json",
                "-Woff",
                "all",
                "--error-count-limit",
                "all",
            ]
            if pkg == "std.unittest.mock":
                cmd.append("--test")
            if pkg.startswith("stdx."):
                cmd.extend(["--import-path", str(stdx)])
            proc = subprocess.run(
                cmd + ["probe.cj"],
                check=False,
                cwd=tmp,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            if proc.returncode == 0 and any(Path(tmp).glob("*.cjo")):
                return
            try:
                errors = json.loads(proc.stderr)["Diags"]
            except (ValueError, KeyError) as e:
                raise RuntimeError(f"{pkg}: {proc.stderr[:1000]}") from e
            for error in errors:
                if error["Severity"] != "error":
                    continue
                index = error["Location"]["Line"] - len(header) - 1
                if not 0 <= index < len(pending):
                    raise RuntimeError(f"{pkg}: {error['Message']}")
                pending[index].error = error["Message"]
            remaining = [c for c in pending if not c.error]
            if len(remaining) == len(pending):
                raise RuntimeError(f"unhandled compiler error in {pkg}")
            pending = remaining


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--stdx", type=Path, help="path to dynamic/stdx with .cjo files")
    p.add_argument("--package", action="append")
    p.add_argument("--report", type=Path)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument(
        "--min-checked",
        type=int,
        default=1,
        help="fail if the number of successfully compiled signatures drops below this floor",
    )
    args = p.parse_args()
    version = subprocess.check_output(["cjc", "-v"], text=True, stderr=subprocess.STDOUT)
    if "Cangjie Compiler: 1.0.6 (cjnative)" not in version:
        p.error("requires cjc 1.0.6 (cjnative)")
    stdx = args.stdx.resolve() if args.stdx else None
    if stdx and not (stdx / "stdx.encoding.json.cjo").exists():
        p.error("expected a .cjo directory for stdx 1.0.6.1")
    if stdx:
        metadata = stdx.parents[1] / "package.json"
        if (
            metadata.exists()
            and json.loads(metadata.read_text(encoding="utf-8-sig")).get("version") != "1.0.6.1"
        ):
            p.error("expected stdx 1.0.6.1")
    if args.jobs < 1 or args.min_checked < 1:
        p.error("jobs and min-checked must be positive")
    if args.report and args.report.resolve() in {args.db.resolve(), MACRO_FIXTURE.resolve()}:
        p.error("refusing to overwrite a test input")
    with closing(connect(args.db)) as db:
        groups = generate(db, stdx, args.package)
    if not groups:
        p.error("no API signatures selected")
    macros = [c for group in groups.values() for c in group if c.context == "macro"]
    if macros:
        compile_macros(macros)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(lambda pkg: compile_package(pkg, groups[pkg], stdx), groups))
    cases = [c for group in groups.values() for c in group]
    failed = [c for c in cases if c.error]
    passed = [c for c in cases if c.code and not c.error]
    info = {
        "total": len(cases),
        "checked": len(passed),
        "failed": len(failed),
        "macros": sum(c.context == "macro" for c in passed),
        "skipped": Counter(c.skip for c in cases if c.skip),
        "documents": len({c.doc for c in passed}),
    }
    print(json.dumps(info, ensure_ascii=False))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {"summary": info, "cases": [vars(c) for c in cases]}, ensure_ascii=False, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
    for c in failed[:15]:
        print(f"{c.doc}#{c.number} {c.error}", file=sys.stderr)
    if len(passed) < args.min_checked:
        print(f"compiled {len(passed)}, expected at least {args.min_checked}", file=sys.stderr)
        return 1
    return int(bool(failed) or not passed)


if __name__ == "__main__":
    raise SystemExit(main())
