"""Positive and negative Linux tool probes. Each starts in its own disposable tree."""
from pathlib import Path

from tool_support import execute, require


def module(root: Path, folder: str, name: str, value: str = "") -> Path:
    path = root / folder
    path.mkdir()
    kind = "static" if value else "executable"
    execute(path, "cjpm", "init", "--name", name, f"--type={kind}")
    if value:
        (path / "src/lib.cj").write_text(
            f'package {name}\npublic func label(): String {{ "{value}" }}\n', encoding="utf-8")
    return path


def configure(app: Path, extra: str) -> None:
    manifest = app / "cjpm.toml"
    base = manifest.read_text(encoding="utf-8").split("[dependencies]")[0]
    # A table cannot be appended to the inline table written by init.
    base = "\n".join(line for line in base.splitlines() if "package-configuration" not in line)
    manifest.write_text(base + "\n" + extra + "\n", encoding="utf-8")


def local_install(root: Path) -> None:
    app = module(root, "app", "billing")
    (app / "src/main.cj").write_text('package billing\nmain() { println("ok") }\n', encoding="utf-8")
    prefix, home = root / "prefix", root / "home"
    home.mkdir()
    prefix.mkdir()
    env = {"HOME": str(home)}
    flags = ("--root", str(prefix))
    execute(app, "cjpm", "install", "--path", ".", *flags, **env)
    binary = prefix / "bin/billing"
    listing = execute(app, "cjpm", "install", "--list", *flags, **env)
    require("billing: v1.0.0" in listing and execute(app, str(binary), **env) == "ok\n", listing)
    execute(app, "cjpm", "uninstall", "billing", *flags, **env)
    require(not binary.exists() and "billing" not in execute(app, "cjpm", "install", "--list", *flags, **env),
            "uninstall left a binary or a package record")
    again = execute(app, "cjpm", "uninstall", "billing", *flags, expected=1, **env)
    require("is not installed" in again, again)


def replace_dependency(root: Path) -> None:
    """Only the entry manifest may substitute a transitive module."""
    app = module(root, "app", "billing")
    module(root, "vendor", "supply", "vendor")
    module(root, "patched", "supply", "patched")
    mid = module(root, "mid", "adapter", "unused")
    (mid / "src/lib.cj").write_text(
        "package adapter\nimport supply.label\npublic func source(): String { label() }\n", encoding="utf-8")
    (app / "src/main.cj").write_text(
        "package billing\nimport adapter.source\nmain() { println(source()) }\n", encoding="utf-8")
    dep = '[dependencies]\nadapter = {path = "../mid"}'
    override = '[replace]\nsupply = {path = "../patched"}'
    configure(mid, '[dependencies]\nsupply = {path = "../vendor"}\n' + override)
    configure(app, dep)
    before = execute(app, "cjpm", "run")
    require(before.startswith("vendor\n"), before)
    configure(app, dep + "\n" + override)
    execute(app, "cjpm", "clean")
    after = execute(app, "cjpm", "run")
    require(after.startswith("patched\n"), after)


def dependency_scopes(root: Path) -> None:
    app = module(root, "app", "billing")
    module(root, "fixtures", "fixtures", "test")
    module(root, "gen", "gen", "build")
    configure(app, '[test-dependencies]\nfixtures = {path = "../fixtures"}\n'
              '[script-dependencies]\ngen = {path = "../gen"}')
    (app / "build.cj").write_text(
        'import gen.label\nimport std.process.Process\n'
        'main(): Int64 { println(label() + ":" + Process.current.arguments[0]); 0 }\n', encoding="utf-8")
    main = app / "src/main.cj"
    main.write_text('package billing\nmain() { println("app") }\n', encoding="utf-8")
    (app / "src/check_test.cj").write_text(
        'package billing\nimport fixtures.label\n@Test\nfunc checkLabel(): Unit {\n'
        '    @Assert(label(), "test")\n}\n', encoding="utf-8")
    execute(app, "cjpm", "build")
    stages = (app / "build-script-cache/release/billing/bin/script-log").read_text(encoding="utf-8")
    require(stages.splitlines() == ["build:pre-build", "build:post-build"], stages)
    suite = execute(app, "cjpm", "test", "--no-color")
    require("PASSED: 1" in suite and "FAILED: 0" in suite, suite)
    for dep in ("fixtures", "gen"):
        main.write_text(f'package billing\nimport {dep}.label\nmain() {{ println(label()) }}\n', encoding="utf-8")
        execute(app, "cjpm", "clean")
        error = execute(app, "cjpm", "build", expected=1)
        diagnostic = "can not find the following dependencies" if dep == "fixtures" else "not added as a dependency"
        require(dep in error and diagnostic in error, error)


def package_options(root: Path) -> None:
    app = module(root, "app", "billing")
    (app / "src/pricing").mkdir()
    (app / "src/pricing/rate.cj").write_text("package billing.pricing\npublic func rate(): Int64 { 42 }\n",
                                             encoding="utf-8")
    (app / "src/main.cj").write_text(
        "package billing\nimport billing.pricing.rate\nmain() { println(rate()) }\n", encoding="utf-8")
    configure(app, '[package.package-configuration."billing.pricing"]\ncompile-option = "-O2"')
    verbose = execute(app, "cjpm", "build", "-V")
    for name in ("billing", "billing.pricing"):
        [command] = [s for s in verbose.splitlines() if f"Compiling package `{name}`:" in s]
        require(("-O2" in command.split()) == (name == "billing.pricing"), command)
    require(execute(app, "./target/release/bin/main") == "42\n", "bad rate")


def inspect_codegen(root: Path) -> None:
    out = root / "out"
    out.mkdir()
    for phase in ("raw", "opt"):
        execute(root, "cjc", "demo.cj", f"--emit-chir={phase}", "--output-dir", "out")
        execute(root, "chir-dis", "out/sample.chir")
        text = root / "sample.chirtxt"
        require("twice" in text.read_text(encoding="utf-8"), f"missing {phase} function")
        text.unlink()
        (out / "sample.chir").unlink()
    link_map = root / "link.txt"
    execute(root, "cjc", "-O2", "--apc=2", "--link-options", f"-Map={link_map}", "demo.cj", "-o", "app")
    require("twice" in link_map.read_text(encoding="utf-8") and execute(root, "./app") == "24\n",
            "linker map or optimized executable differs")


def recover_trace(root: Path) -> None:
    """The map must actually restore source locations of this binary."""
    (root / "error.cj").write_text(
        'package traceapp\nfunc reportFailure(): Unit {\n    throw Exception("trace probe")\n}\n'
        'main() {\n    reportFailure()\n}\n', encoding="utf-8")
    execute(root, "cjc", "--fobf-layout", "--obf-sym-output-mapping", "symbols.map", "error.cj", "-o", "app")
    trace = execute(root, "./app", expected=1)
    require("trace probe" in trace and "reportFailure" not in trace, trace)
    (root / "trace.txt").write_text(trace, encoding="utf-8")
    missing = execute(root, "cjtrace-recover", "-f", "trace.txt", "-m", "missing.map", expected=1)
    require("missing.map" in missing, missing)
    result = execute(root, "cjtrace-recover", "-f", "trace.txt", "-m", "symbols.map")
    require("traceapp.reportFailure()" in result and "error.cj:3)" in result and "error.cj:6)" in result, result)


def macro_modules(root: Path) -> None:
    """Use two independently compiled macro modules in one caller."""
    other = root / "adjust"
    (other / "src").mkdir(parents=True)
    config = (root / "ops/cjpm.toml").read_text(encoding="utf-8")
    (other / "cjpm.toml").write_text(config.replace('"ops"', '"adjust"'), encoding="utf-8")
    (other / "src/adjust.cj").write_text(
        "macro package adjust\nimport std.ast.*\n"
        "public macro OneMore(input: Tokens): Tokens { return quote(($(input)) + 1) }\n", encoding="utf-8")
    (root / "src/main.cj").write_text(
        "package consumer\nimport ops.Twice\nimport adjust.OneMore\n"
        "main() { println(@Twice(4)); println(@OneMore(4)) }\n", encoding="utf-8")
    missing = execute(root, "cjpm", "check", expected=1)
    require("adjust" in missing, missing)
    with (root / "cjpm.toml").open("a", encoding="utf-8") as out:
        out.write('\n  adjust = { path = "adjust" }\n')
    graph = execute(root, "cjpm", "tree")
    require("ops" in graph and "adjust" in graph, graph)
    output = execute(root, "cjpm", "run")
    require(output.startswith("8\n5\n"), output)


def test_coverage(root: Path) -> None:
    """The test runner replaces main. Both application branches stay uncovered."""
    execute(root, "cjc", "--test", "--coverage", "branch.cj", "branch_test.cj", "-o", "suite")
    require("verifyTotal" in execute(root, "./suite"), "test entry point did not run")
    execute(root, "cjcov", "--html-details", "-o", "detail")
    app = (root / "detail/branch.cj.html").read_text(encoding="utf-8")
    suite = (root / "detail/branch_test.cj.html").read_text(encoding="utf-8")
    require(all(any("uncoveredLine" in line and call in line for line in app.splitlines())
                for call in ('println("none")', 'println(args[0])')), "main path unexpectedly covered")
    require(any("coveredLine" in line and "uncoveredLine" not in line and "@Assert" in line
                for line in suite.splitlines()), "test assertion missing from coverage")


def unused_parameter(root: Path) -> None:
    """An anonymous positional parameter keeps the call shape and has no unused binding."""
    for name in ("value", "_value", "_"):
        (root / "callback.cj").write_text(
            f'public func ignore({name}: String): Int64 {{ 1 }}\nmain() {{ println(ignore("input")) }}\n',
            encoding="utf-8")
        output = execute(root, "cjc", "--diagnostic-format=noColor", "callback.cj", "-o", "callback")
        if name == "_":
            require("warning:" not in output, output)
        else:
            require(f"warning: unused variable:'{name}'" in output, output)
        require(execute(root, "./callback") == "1\n", "changed call shape")
