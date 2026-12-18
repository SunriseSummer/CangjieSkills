"""One project adapter for the seeded maintenance and retained CLI experiments."""
import json
from pathlib import Path
import shutil
import sys

import accept_case
import accept_cli
import extended
import projects

ROOT = accept_case.ROOT
TARGETS = {
    "annotated_registry": ["std.ref.class.weakref", "std.reflect.class.classtypeinfo"],
    "decimal_invoice": ["std.math.numeric.struct.decimal.rescale", "std.math.enum.roundingmode.value-halfup"],
    "unicode_lexer": ["std.core.struct.string.runes", "std.unicode.interface.unicoderuneextension.isletter",
                      "std.unicode.interface.unicoderuneextension.isnumber"],
    "binary_frame_fix": ["std.binary.interface.littleendianorder.readlittleendian",
                         "std.binary.interface.bigendianorder.writebigendian"],
    "bounded_mailbox_fix": ["std.collection.concurrent.class.arrayblockingqueue.tryadd",
                            "std.collection.concurrent.class.arrayblockingqueue.tryremove",
                            "std.sync.interface.condition.notifyall"],
    "source_catalog_increment": ["std.fs.class.directory.walk", "std.regex.class.regex.find"],
    "metric_book_fix": ["std.collection.concurrent.class.concurrenthashmap.addifabsent",
                        "std.sync.class.atomicint64.fetchadd"],
    "countdown_latch": ["std.sync.class.mutex.condition", "std.sync.interface.condition.wait",
                        "std.sync.interface.condition.notifyall"],
    "tool_probe": ["std.env.func.getvariable-string",
                   "std.process.func.executewithoutput-string-array-string-path-map-string-string-pr-9be6e6c3"],
    "cli_log_report": ["std.regex.class.regex", "std.argopt.func.parsearguments-array-string-array-argumentspec"],
    "sha256_lines": ["stdx.crypto.digest.class.sha256", "stdx.encoding.hex.func.tohexstring-array-byte"],
    "json_config": ["stdx.encoding.json.class.jsonvalue.fromstr", "stdx.encoding.json.class.jsonobject.get"],
    "zlib_roundtrip": ["stdx.compress.zlib.class.compressoutputstream",
                       "stdx.compress.zlib.class.decompressinputstream"],
}


def specification(task: Path):
    if task.name in projects.NAMES:
        return projects.specification(task)
    if task.name not in accept_cli.TESTS:
        return json.loads((task / "case.json").read_text(encoding="utf-8"))
    seed = task / "seed"
    editable = sorted(p.relative_to(seed).as_posix() for p in (seed / "src").glob("*.cj"))
    if not editable:
        editable = ["src/main.cj"]
    if task.name in accept_cli.STDX or task.name == "cli_log_report":
        editable.append("src/logic.cj")
    return {"editable": editable, "tests": accept_cli.TESTS[task.name], "knowledge": TARGETS[task.name]}


def prepare(task, project, skill, archive):
    if task.name in projects.NAMES:
        return projects.prepare(task, project, skill, archive)
    if task.name not in accept_cli.TESTS:
        return accept_case.prepare(task, project, skill, archive)
    if (task / "seed").is_dir():
        shutil.copytree(task / "seed", project)
    else:
        project.mkdir()
        accept_case.run(project, "cjpm", "init", "--name", task.name, "--type=executable")
    test = accept_cli.frozen_test(task).name
    shutil.copyfile(task / test, project / "src" / test)
    if "src/logic.cj" in specification(task)["editable"]:
        (project / "src/logic.cj").write_text(f"package {task.name}\n", encoding="utf-8")
    if task.name in accept_cli.STDX:
        accept_case.require(archive and archive.is_file(), "need a local stdx archive")
        accept_case.run(project, sys.executable, skill / "scripts/setup_stdx.py", "--offline",
                        "--archive", archive.resolve(), "--project", project, "--destination", project.parent / "stdx")


def check(task, project, skill, archive):
    if task.name in projects.NAMES:
        return extended.check(task, project, skill, archive)
    if task.name in accept_cli.TESTS:
        actual = {p.relative_to(project).as_posix() for p in project.rglob("*.cj")}
        expected = {*specification(task)["editable"], f"src/{accept_cli.frozen_test(task).name}"}
        accept_case.require(actual == expected, "unexpected or missing CLI source files")
        accept_cli.check(task.name, project, skill, archive)
        return accept_cli.TESTS[task.name]
    return accept_case.check(task, project, skill, archive)


def successful(result):
    """A successful independent build alone does not prove that the agent verified its last edit."""
    return bool(result["accepted"] and result["exit"] == 0 and result["status"] == "success"
                and result["models"] == ["deepseek-flash"] and result["searches"] > 0
                and result["queries"] > 0 and result["verified_after_edit"])
