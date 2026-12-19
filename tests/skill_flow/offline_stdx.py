"""Exercise the packaged setup CLI with concurrent callers, a genuine SDK and a pinned local ZIP."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import zlib

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agents/skills/cangjie-coding"


def require(condition, message):
    if not condition:
        raise ValueError(message)


ENCODING_PROBE = Path(__file__).with_name("encoding.cj")
HTTP_PROBE = Path(__file__).with_name("http2_limits.cj")
CERT_PROBE = Path(__file__).with_name("certificates.cj")
FIXTURES = ROOT / "e2etests/secure_local_sync/fixtures"


def check_encoding(lines):
    require(lines[:5] == ['"a"', 'a', '[]', '["a",2]', '0aff'], "JSON or hexadecimal rendering changed")
    require(len(lines) == 13, "missing stream observations")
    for offset, bits in ((5, -15), (9, 31)):
        empty, closed, flushed, finished = map(bytes.fromhex, lines[offset:offset + 4])
        require(not empty and not closed, "empty write should not start the encoder")
        decoder = zlib.decompressobj(bits)
        payload = decoder.decompress(flushed)
        require(not decoder.eof and finished.startswith(flushed), "flush should not finish the stream")
        payload += decoder.decompress(finished[len(flushed):])
        require(decoder.eof and not decoder.unused_data and payload == b"test", "wrong wrapper or truncated data")


def exercise(folder, archive):
    app = folder / "app"
    app.mkdir()
    prefix = folder / "shared"
    home = folder / "home"
    home.mkdir()

    def run(*argv, **env):
        child = subprocess.run(argv, cwd=app, env={**os.environ, "HOME": str(home), **env},
                               capture_output=True, text=True, timeout=90)
        require(child.returncode == 0, child.stderr[:600] + child.stdout[:600])
        return child.stdout

    run("cjpm", "init", "--name", "configtest", "--type=executable")
    manifest = app / "cjpm.toml"
    original = tomllib.loads(manifest.read_text(encoding="utf-8"))

    def install(project):
        return run(sys.executable, "-I", "-B", SKILL / "scripts/setup_stdx.py", "--archive", archive,
                   "--offline", "--destination", prefix, "--project", project)

    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(install, [app, manifest, app]))
    require(all("stdx 1.0.6.1" in s for s in results), "setup selected an unexpected version")
    [receipt] = prefix.glob("*/install.json")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    require(data["archive_sha256"] == sha256(archive.read_bytes()).hexdigest()
            and data["stdx_version"] == "1.0.6.1" and data["platform"] == "linux-x64", "wrong installed ZIP")
    dynamic = receipt.parent / "dynamic/stdx"
    config = manifest.read_bytes()
    parsed = tomllib.loads(config.decode())
    target = parsed.pop("target")
    require(parsed == original and target == {
        "x86_64-unknown-linux-gnu": {"bin-dependencies": {"path-option": [str(dynamic)]}}
    }, "concurrent edits changed unrelated fields or duplicated a dependency")
    install(manifest)
    require(manifest.read_bytes() == config, "setup should be idempotent")
    for probe in (HTTP_PROBE, ENCODING_PROBE, CERT_PROBE):
        (app / "src" / probe.name).write_bytes(probe.read_bytes())
    (app / "src/main.cj").write_text(
        'package configtest\nimport stdx.encoding.hex.toHexString\n'
        'main(args: Array<String>) {\n    println(toHexString([0x01u8, 0x23u8]))\n    checkHeaderLimits()\n    checkLocalLogging()\n    checkEncoding()\n    checkCertificates(args)\n}\n', encoding="utf-8")
    run("cjpm", "build")
    path = os.pathsep.join([str(dynamic), os.environ.get("LD_LIBRARY_PATH", "")])
    certs = [FIXTURES / name for name in ("sync_server.pem", "sync_ca.pem", "rogue_ca.pem")]
    actual = run("./target/release/bin/main", *certs, LD_LIBRARY_PATH=path).splitlines()
    require(actual[:1] == ["0123"], "bad linked result")
    require(actual[1:5] == ["4294967295", "0", "8192", "32768"], f"HTTP/2 header limits changed: {actual[1:5]}")
    require(actual[5:7] == ["true", "true"], "explicit HTTP loggers not installed")
    check_encoding(actual[7:-6])
    require(actual[-6:] == ["true", "false", "true", "true", "false", "false"],
            f"unexpected DNS, IP, chain or expiry check: {actual[-6:]}")

    # Recompile the same program fragment with an immutable receiver.
    invalid = app / "immutable.cj"
    invalid.write_text(CERT_PROBE.read_text(encoding="utf-8").replace("var tls =", "let tls ="), encoding="utf-8")
    result = subprocess.run(["cjc", "--output-type=staticlib", "--diagnostic-format=noColor",
                             "--import-path", dynamic, invalid], cwd=app, env=dict(os.environ, HOME=str(home)),
                            capture_output=True, text=True, timeout=60)
    require(result.returncode != 0 and "cannot assign to immutable value" in result.stderr
            and "tls.verifyMode" in result.stderr, "expected an immutable TLS configuration diagnostic")
    return {"encoding_probe_sha256": sha256(ENCODING_PROBE.read_bytes()).hexdigest(),
            "certificate_probe_sha256": sha256(CERT_PROBE.read_bytes()).hexdigest(),
            "certificates": actual[-6:],
            "archive_sha256": data["archive_sha256"], "callers": len(results), "result": "0123",
            "http2_limits": actual[1:5], "http2_probe_sha256": sha256(HTTP_PROBE.read_bytes()).hexdigest(),
            "database_sha256": sha256((SKILL / "references/knowledge.sqlite3").read_bytes()).hexdigest(),
            "probe_sha256": sha256(Path(__file__).read_bytes()).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        result = exercise(Path(tmp), args.archive.resolve())
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2)
    print("PASS concurrent offline install, manifest reuse and dynamic stdx call")
