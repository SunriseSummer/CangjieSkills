"""Exercise the actual Linux tools in isolated, short-lived projects."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import shutil
from xml.etree import ElementTree

import engineering
from tool_support import execute, require


def macro_build(root: Path) -> None:
    """Expand two macros using cjc, then resolve the same graph through cjpm."""
    call = "src/main.cj"
    early = execute(root, "cjc", call, "-o", "app", expected=1)
    require("can not find package 'ops'" in early, early)
    out = root / "compiled"
    out.mkdir()
    execute(root, "cjc", "ops/src/ops.cj", "--compile-macro", "--output-dir", "compiled")
    require((out / "ops.cjo").is_file() and (out / "lib-macro_ops.so").is_file(),
            "missing macro library or package metadata")
    execute(root, "cjc", "--debug-macro", "--parallel-macro-expansion",
            "--import-path", "compiled", call, "-o", "app")
    expanded = (root / "src/main.cj.macrocall").read_text(encoding="utf-8")
    require("@Twice" in expanded and "@Shift" in expanded, expanded)
    output = execute(root, "./app")
    require(output == "10\n11\n", output)
    shutil.rmtree(out)
    order = execute(root, "cjpm", "check")
    require("ops -> consumer" in order, order)
    tree = execute(root, "cjpm", "tree")
    require("consumer" in tree and "ops" in tree, tree)
    built = execute(root, "cjpm", "run")
    require(built.startswith(output), built)


def formatting(root: Path) -> None:
    """Check actual formatting, formatting scope and configuration, not just CLI exits."""
    sample = root / "format.cj"
    before = sample.read_text(encoding="utf-8")
    expected = """package hello

func count(n: Int64): Int64 {
    if (n > 0) {
        n + 1
    } else {
        0
    }
}
"""
    dest = root / "formatted.cj"
    execute(root, "cjfmt", "-f", sample.name, "-o", dest.name)
    require(dest.read_text(encoding="utf-8") == expected, "unexpected formatted text")
    require(sample.read_text(encoding="utf-8") == before, "overwrote input despite -o")
    execute(root, "cjfmt", "-f", sample.name, "-o", dest.name, "-l", "2:2")
    partial = dest.read_text(encoding="utf-8")
    require("func count(n: Int64)" in partial and "if(n>0)" in partial, partial)
    folder = root / "sources"
    folder.mkdir()
    shutil.copy(sample, folder)
    execute(root, "cjfmt", "-d", folder.name)
    require((folder / sample.name).read_text(encoding="utf-8") == expected, "directory formatting")
    config = Path(os.environ["CANGJIE_HOME"]) / "tools/config/cangjie-format.toml"
    data = config.read_text(encoding="utf-8").replace("indentWidth = 4", "indentWidth = 2")
    (root / "layout.toml").write_text(data, encoding="utf-8")
    execute(root, "cjfmt", "-c", "layout.toml", "-f", sample.name)
    require(sample.read_text(encoding="utf-8") == expected.replace("    ", "  "), "custom indentation")


def lint(root: Path) -> None:
    source = root / "lint"
    source.mkdir()
    shutil.copy(root / "notice.cj", source)
    execute(root, "cjlint", "-f", "lint", "-r", "csv", "-o", "audit")
    report = (root / "audit.csv").read_text(encoding="utf-8")
    for item in ("G.NAM.04", "G.DCL.02", "G.VAR.01", "notice.cj"):
        require(item in report, report)


def coverage(root: Path) -> None:
    """Distinguish one taken branch from fully exercising the decision."""
    execute(root, "cjc", "-O0", "-g", "--coverage", "branch.cj", "-o", "sample")
    require(execute(root, "./sample") == "none\n", "wrong branch")
    require(any(root.glob("*.gcno")) and any(root.glob("*.gcda")), "no instrumented output")
    execute(root, "cjcov", "--root=./", "-o", "html", "--html-details")
    for name in ("index.html", "branch.cj.html"):
        require((root / "html" / name).stat().st_size > 0, name)
    execute(root, "cjcov", "-b", "-x", "-o", "xml")
    coverage = ElementTree.parse(root / "xml/coverage.xml").getroot()
    require(coverage.findtext("coverage-branch") == "1" and coverage.findtext("total-branch") == "2",
            "expected one covered branch out of two")
    require(0 < int(coverage.findtext("coverage-line")) < int(coverage.findtext("total-line")),
            "expected partial line coverage")


def project(root: Path) -> None:
    execute(root, "cjpm", "init", "--name", "branch")
    shutil.copyfile(root / "branch.cj", root / "src/main.cj")
    shutil.copy(root / "branch_test.cj", root / "src")
    execute(root, "cjpm", "build", "-j", "2")
    direct = execute(root, "./target/release/bin/main", "--mode=fast")
    launch = execute(root, "cjpm", "run", "--run-args=--mode=fast")
    require(direct == "--mode=fast\n" and launch.startswith("--mode\n"), launch)
    suite = execute(root, "cjpm", "test")
    require("TOTAL: 1" in suite and "verifyTotal" in suite, suite)
    execute(root, "cjc", "--test", "branch.cj", "branch_test.cj", "-o", "suite")
    output = execute(root, "./suite")
    require("TOTAL: 1" in output and "verifyTotal" in output, output)
    scan = json.loads(execute(root, "cjc", "--scan-dependency", "branch.cjo"))
    dependencies = {d["package"] for d in scan["dependencies"]}
    require(scan["package"] == "branch" and "std.unittest" in dependencies, str(scan))


def compiler(root: Path) -> None:
    require("1.0.6" in execute(root, "chir-dis", "-v"), "unexpected chir-dis version")
    execute(root, "cjc", "--output-type=staticlib", "error_interface.cj", "-o", "liberror.a")
    package = root / "branch"
    package.mkdir()
    shutil.copy(root / "branch.cj", package)
    execute(root, "cjc", "-O2", "-p", "branch", "-o", "direct")
    require(execute(root, "./direct", "example") == "example\n", "wrong main argument")
    emit = ["--output-type=staticlib", "-p", "branch", "-o", "libbranch.a"]
    diagnostic = execute(root, "cjc", "--diagnostic-format=noColor", *emit)
    require("warning: unused function:'main'" in diagnostic, diagnostic)
    suppressed = execute(root, "cjc", "-Woff", "unused", *emit)
    require("warning" not in suppressed and (root / "libbranch.a").is_file(), suppressed)
    unsupported = execute(root, "cjc", "--experimental", "--enable-eh", "branch.cj", expected=1)
    require("invalid option" in unsupported and "--enable-eh" in unsupported, unsupported)


def ffi(root: Path) -> None:
    libs = root / "libs"
    libs.mkdir()
    compiler = shutil.which("clang") or shutil.which("gcc")
    require(bool(compiler), "install Clang or GCC for C interop probes")
    execute(root, compiler, "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
            "-fstack-protector-all", "convert.c", "-o", "libs/libscale.so")
    env = {"LD_LIBRARY_PATH": str(libs) + os.pathsep + os.environ["LD_LIBRARY_PATH"]}
    execute(root, "cjc", "main.cj", "-Llibs", "-lscale", "-o", "direct", **env)
    require(execute(root, "./direct", **env) == "-42\n", "wrong result from linked C function")
    execute(root, "cjpm", "init", "--name", "linkcheck")
    shutil.copy(root / "main.cj", root / "src")
    with (root / "cjpm.toml").open("a", encoding="utf-8") as f:
        f.write('\n[ffi.c]\nscale = { path = "./libs" }\n')
    execute(root, "cjpm", "build", **env)
    output = execute(root, "cjpm", "run", **env)
    require(output.startswith("-42\n"), output)


def package_graph(root: Path) -> None:
    """Check package discovery, same-package extensions and both edges of a cycle."""
    execute(root, "cjpm", "init", "--name", "graph")
    src = root / "src"

    def write(relative: str, code: str) -> None:
        path = src / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code.strip() + "\n", encoding="utf-8")

    write("empty/island/item.cj", "package graph.empty.island\npublic func hidden() { 0 }")
    write("sub/item.cj", """
package graph.sub
public class Datum {}
extend Datum {
    public func amount(): Int64 { 17 }
}""")
    write("main.cj", """
package graph
import graph.sub.Datum
main() { println(Datum().amount()) }""")
    before = execute(root, "cjpm", "check")
    require("graph.empty.island" not in before and "will not be scanned" in before, before)
    write("empty/entry.cj", "package graph.empty\npublic func found() { 1 }")
    after = execute(root, "cjpm", "check")
    require("graph.empty.island" in after, after)
    result = execute(root, "cjpm", "run")
    require(result.startswith("17\n"), result)
    write("sub/a.cj", """
package graph.sub
import graph.sibling.measure
public func exported() { measure() }""")
    write("sibling/b.cj", """
package graph.sibling
import graph.sub.exported
public func measure() { exported() }""")
    cycle = execute(root, "cjpm", "check", expected=1)
    for detail in ("cyclic dependency", "graph.sub -> graph.sibling", "graph.sibling -> graph.sub"):
        require(detail in cycle, cycle)


def debugger(root: Path) -> None:
    """Load a local debug binary and resolve locations. No process attachment required."""
    execute(root, "cjc", "-g", "-O0", "demo.cj", "-o", "sample")
    output = execute(root, "cjdb", "--no-lldbinit", "-b", "-o", "b demo.cj:5",
                     "-o", "b twice", "-o", "breakpoint set --file demo.cj --line 6 --condition n==12",
                     "-o", "breakpoint list", "./sample")
    for expected in ("Current executable set to", "sample::twice(Int64)",
                     "file = 'demo.cj', line = 5", "name = 'twice', locations = 1",
                     "file = 'demo.cj', line = 6", "Condition: n==12"):
        require(expected in output, output)
    require(output.count("locations = 1") == 3, output)


def lint_filters(root: Path) -> None:
    """Compare default checks to file-level exclusion, rule filtering and a custom syntax ban."""
    src = root / "lint"
    src.mkdir()
    shutil.copy(root / "notice.cj", src)
    shutil.copy(root / "extra.cj", src)
    config = root / "choice/config"
    shutil.copytree(Path(os.environ["CANGJIE_HOME"]) / "tools/config", config)

    def inspect(name: str, *args: str) -> str:
        execute(root, "cjlint", "-f", "lint", "-r", "csv", "-o", name, *args)
        return (root / f"{name}.csv").read_text(encoding="utf-8")

    default = inspect("all")
    for rule in ("G.FMT.15:", "G.EXP.02:", "G.ERR.03:"):
        require(rule in default, default)
    require("G.FMT.13:" not in default, default)
    filtered = inspect("filtered", "-e", "extra.cj")
    require("extra.cj" not in filtered and "notice.cj" in filtered, filtered)
    rules = config / "cjlint_rule_list.json"
    rules.write_text('{"RuleList":["G.FMT.15"]}', encoding="utf-8")
    selected = inspect("limited", "-c", str(config.parent))
    require("G.FMT.15:" in selected and len(selected.splitlines()) == 2, selected)
    rules.write_text('{"RuleList":["G.SYN.01","G.FMT.13"]}', encoding="utf-8")
    (config / "structural_rule_G_SYN_01.json").write_text('{"SyntaxKeyword":["Let"]}', encoding="utf-8")
    banned = inspect("restricted", "-c", str(config.parent))
    require("G.FMT.13:" in banned and "G.SYN.01:" in banned and "let variable" in banned, banned)


def format_diagnostics(root: Path) -> None:
    execute(root, "cjfmt", "-f", "style.cj")
    result = (root / "style.cj").read_text(encoding="utf-8")
    require("public open class Foo" in result and "public static func name()" in result, result)
    require("     * first\n     * next\n     */" in result, result)
    malformed = root / "broken.cj"
    text = "func broken() { !@ }\n"
    malformed.write_text(text, encoding="utf-8")
    diagnostic = execute(root, "cjfmt", "-f", malformed.name)
    require("expected expression" in diagnostic and malformed.read_text(encoding="utf-8") == text, diagnostic)


def workspace(root: Path) -> None:
    for name, folder in (("one", "app"), ("two", "two")):
        (root / folder).mkdir()
        execute(root / folder, "cjpm", "init", "--name", name, "--type=executable")
    manifest = root / "cjpm.toml"
    manifest.write_text('[workspace]\nmembers = ["app", "two"]\n', encoding="utf-8")
    order = execute(root, "cjpm", "check")
    require("one -> two" in order or "two -> one" in order, order)
    # --member takes the workspace path, even if the package name differs.
    invalid = execute(root, "cjpm", "build", "--member", "one", expected=1)
    require("member module path" in invalid, invalid)
    execute(root, "cjpm", "build", "-m", "app", "--no-feature-deduce")
    products = root / "target/release/bin"
    require((products / "one").is_file() and not (products / "two").exists(), "wrong workspace subset")
    unknown = execute(root, "cjpm", "build", "-m", "app", "--enable-features", "missing", expected=1)
    require("did not match with any of the features" in unknown, unknown)
    with manifest.open("a", encoding="utf-8") as stream:
        stream.write('[package]\nname = "collision"\n')
    conflict = execute(root, "cjpm", "check", expected=1)
    require("only one of 'workspace' or 'package'" in conflict, conflict)
    extension = root / "cjpm-probecheck"
    extension.write_text('#!/bin/sh\nprintf "echo=%s\\n" "$1"\n', encoding="utf-8")
    extension.chmod(0o700)
    output = execute(root, "cjpm", "probecheck", "hi", PATH=f"{root}:{os.environ['PATH']}")
    require(output == "echo=hi\n", output)


def project_coverage(root: Path) -> None:
    execute(root, "cjpm", "init", "--name", "branch")
    shutil.copy(root / "branch.cj", root / "src/main.cj")
    shutil.move(root / "branch_test.cj", root / "src")
    execute(root, "cjpm", "build", "--coverage")
    result = execute(root, "cjpm", "test", "--coverage")
    require("TOTAL: 1" in result, result)
    execute(root, "cjcov", "--html-details", "-o", "all", "-x")
    pages = {p.name for p in (root / "all").glob("*.cj.html")}
    require(pages == {"src_branch_test.cj.html", "src_main.cj.html"}, str(pages))
    execute(root, "cjcov", "--html-details", "-o", "excluded", "-e", str(root / "src/branch_test.cj"))
    remaining = {p.name for p in (root / "excluded").glob("*.cj.html")}
    require(remaining == {"src_main.cj.html"}, str(remaining))


def mock_annotation(root: Path) -> None:
    normal = execute(root, "cjc", "--mock=on", "mock_non_test.cj", "-o", "normal", expected=1)
    require("mocking features can be used only in the test mode" in normal, normal)
    disabled = execute(root, "cjc", "--test", "--mock=off", "mock.cj", "-o", "blocked", expected=1)
    require("mocking features are disabled" in disabled, disabled)
    for flags in ([], ["--mock=on"]):
        execute(root, "cjc", "--test", *flags, "mock.cj", "-o", "mock_suite")
        output = execute(root, "./mock_suite")
        require("TOTAL: 1" in output and "CASE: testCall" in output and "PASSED" in output, output)


def profile_environment(root: Path) -> None:
    """Distinguish the Linux SDK default from explicit absent and replace."""
    execute(root, "cjpm", "init", "--name", "environment")
    manifest = root / "cjpm.toml"
    header = manifest.read_text(encoding="utf-8") + """
[profile.test]
  report-path = "reports"
  report-format = "xml"
  random-seed = 17
[profile.test.env]
"""
    (root / "src/main.cj").write_text("""package environment
import std.env.getVariable
main(): Unit { println(getVariable("CJ_TEST_MODE") ?? "live") }
""", encoding="utf-8")
    for policy, expected in (("", "offline"), ("absent", "host"), ("replace", "offline")):
        extra = f', splice-type = "{policy}"' if policy else ""
        manifest.write_text(header + '  CJ_TEST_MODE = { value = "offline"' + extra + ' }\n', encoding="utf-8")
        (root / "src/mode_test.cj").write_text(f"""package environment
import std.env.getVariable
@Test
func mode(): Unit {{ @Assert(getVariable("CJ_TEST_MODE") ?? "", "{expected}") }}
""", encoding="utf-8")
        execute(root, "cjpm", "clean")
        output = execute(root, "cjpm", "test", "--no-color", CJ_TEST_MODE="host")
        require("TOTAL: 1" in output and "PASSED: 1" in output, output)
        files = list((root / "reports/tests").glob("*.xml"))
        require(len(files) == 1 and ElementTree.parse(files[0]).getroot().get("tests") == "1", str(files))
        shutil.rmtree(root / "reports")
    output = execute(root, "cjpm", "run", CJ_TEST_MODE="host")
    require(output.startswith("host\n"), output)


def micro_benchmark(root: Path) -> None:
    """Check discovery and real measurements without a machine-dependent time limit."""
    execute(root, "cjpm", "init", "--name", "timing")
    (root / "src/measure_test.cj").write_text("""package timing
@Test
class Batch {
    let rows = Array<String>(128, repeat: "item")
    var sink = ""
    @Bench
    func joinBatch(): Unit { sink = String.join(rows, delimiter: ",") }
}
""", encoding="utf-8")
    dry = execute(root, "cjpm", "bench", "--dry-run", "--no-color")
    require("TCS: Batch" in dry and "TOTAL: 1, SKIPPED: 0" in dry, dry)
    execute(root, "cjpm", "bench", "--no-color", "--report-format", "csv", "--report-path", "samples")
    rows = []
    for report in (root / "samples/benchmarks").glob("*.csv"):
        with report.open(encoding="utf-8", newline="") as stream:
            rows.extend(csv.DictReader(stream))
    require(len(rows) == 1 and rows[0]["Case"] == "joinBatch" and rows[0]["Unit"]
            and float(rows[0]["Median"]) > 0 and float(rows[0]["Err%"]) >= 0, repr(rows))


WORKFLOWS = {
    "unused_parameter": ("tools", engineering.unused_parameter),
    "macro_modules": ("macros", engineering.macro_modules),
    "test_coverage": ("tools", engineering.test_coverage),
    "local_install": ("tools", engineering.local_install),
    "replace_dependency": ("tools", engineering.replace_dependency),
    "dependency_scopes": ("tools", engineering.dependency_scopes),
    "package_options": ("tools", engineering.package_options),
    "inspect_codegen": ("tools", engineering.inspect_codegen),
    "recover_trace": ("tools", engineering.recover_trace),
    "micro_benchmark": ("tools", micro_benchmark),
    "profile_environment": ("tools", profile_environment),
    "mock_annotation": ("tools", mock_annotation),
    "package_graph": ("tools", package_graph),
    "macro_build": ("macros", macro_build),
    "ffi": ("ffi", ffi),
    "formatting": ("tools", formatting),
    "lint": ("tools", lint),
    "coverage": ("tools", coverage),
    "compiler": ("tools", compiler),
    "project": ("tools", project),

    "debugger": ("tools", debugger),
    "lint_filters": ("tools", lint_filters),
    "format_diagnostics": ("tools", format_diagnostics),
    "workspace": ("tools", workspace),
    "project_coverage": ("tools", project_coverage),
}
