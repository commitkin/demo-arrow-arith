"""Run the Apache Arrow incident with Commitkin's released Cargo suite driver."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "rust:1.100.1-bookworm@sha256:544d4010f765adba2f996d292a7c7e17ba6e980e9e55752568d861fa292bd601"
BASE = "07216ae8fdc29073969920cb4957793dd47565e4"
HEAD = "d522b4b0a9443f51ee4a3516af4ef0ec22cdc617"
RUNNER = "1096dcfe33e487c86e158fa0881dcde2336f2568"
RELEASE_SHA = "1a7964611d71df112cb1730f2ee67324fcf4d0fc6606acbbe9bfe06df124637c"
DRIVER_SHA = "b9c6ab6a5e378b97ebc97d79caf216c95e2244d45de1a04589aec2869e5ffbe1"
ARROW_SHA = "64656a1e0b13ca766f8440752e9a93e11014eec7b67909986f83ed0ab1fe37b8"

# The production driver stores libtest stdout in its per-attempt event directory.
# Preserve it in the public local log before Docker removes the container.
CAPTURE = """import json
from pathlib import Path
import subprocess
import sys

status = subprocess.run([sys.executable, "/cargo_suite.py", "test", "Cargo.lock", "chrono"]).returncode
for event_file in sorted(Path("/tmp/commitkin-rust-events").glob("*")):
    event = json.loads(event_file.read_text())
    if event["kind"] == "test":
        print(event["output"], end="")
    elif event["kind"] == "compile" and event["name"] in {"chrono", "arrow_arith"}:
        print("rustc", event["name"], "from", event["manifest"], "exit", event["status"])
        for path in event["externs"]:
            if Path(path).name.startswith("libchrono-"):
                print("  --extern chrono=" + path)
sys.exit(status)
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(url, path, checksum=None):
    subprocess.run(["curl", "-fsSL", "--retry", "3", url, "-o", path], check=True)
    if checksum and sha(path) != checksum:
        raise ValueError(f"Checksum mismatch: {path.name}")


def container(mounts, *command, network="none"):
    args = ["docker", "run", "--rm", "--platform", "linux/amd64", "--network", network,
            "-e", 'COMMITKIN_COMMAND=["cargo","test","--lib"]', "-e", "CARGO_BUILD_JOBS=4"]
    for mount in mounts:
        args.extend(["-v", mount])
    return subprocess.run([*args, IMAGE, *command], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True)


def archive(source, destination):
    with tarfile.open(destination, "w") as tar:
        for name in ("Cargo.toml", "Cargo.toml.orig", "Cargo.lock", "src"):
            tar.add(source / name, arcname=f"arrow-arith-54.2.0/{name}")


def replay(work, logs, cache):
    driver = work / "cargo_suite.py"
    fetch(f"https://raw.githubusercontent.com/commitkin/commitkin/{RUNNER}/runner/assets/cargo_suite.py",
          driver, DRIVER_SHA)
    arrow = work / "arrow.crate"
    fetch("https://static.crates.io/crates/arrow-arith/arrow-arith-54.2.0.crate", arrow, ARROW_SHA)
    with tarfile.open(arrow) as tar:
        tar.extractall(work, filter="data")
    downstream = work / "arrow-arith-54.2.0"
    for path in [downstream / "Cargo.toml", *(downstream / "src").glob("**/*.rs")]:
        if sha(path) != sha(ROOT / path.relative_to(downstream)):
            raise ValueError(f"Downstream source differs from published crate: {path.name}")
    shutil.copyfile(ROOT / "Cargo.lock", downstream / "Cargo.lock")
    original = work / "arrow.tar"
    archive(downstream, original)
    fix = ROOT / "demo/arrow-7198.diff"
    # The published manifest has Cargo's normalized dependency table.
    patch = fix.read_text().split("diff --git a/arrow-arith/", 1)[1]
    subprocess.run(["patch", "-p2", "--batch"], cwd=downstream,
                   input="diff --git a/arrow-arith/" + patch, text=True, check=True)
    manifest = downstream / "Cargo.toml"
    old = '[dependencies.chrono]\nversion = "0.4.34"'
    if manifest.read_text().count(old) != 1:
        raise ValueError("Unexpected Chrono requirement")
    manifest.write_text(manifest.read_text().replace(old, old.replace("0.4.34", "0.4.40")))
    fixed = work / "fixed.tar"
    archive(downstream, fixed)

    common = [f"{driver}:/cargo_suite.py:ro", f"{cache}:/opt/commitkin/cargo"]
    def run(title, mounts, args, expected=0, network="none"):
        result = container([*common, *mounts], *args, network=network)
        (logs / f"{title}.log").write_text(result.stdout)
        print(f"{title}: exit {result.returncode}", flush=True)
        if result.returncode != expected:
            raise RuntimeError(result.stdout[-5000:])
        return result.stdout

    run("toolchain", [], ["sh", "-ec", "rustc -vV && cargo -V && uname -m"])
    suite = ["python3", "/cargo_suite.py"]
    run("prepare", [f"{original}:/inputs/source.tar:ro"],
        [*suite, "prepare", "Cargo.lock"], network="bridge")
    artifacts = {}
    for label, revision in [("base", BASE), ("candidate", HEAD)]:
        source = work / f"{label}.tar.gz"
        fetch(f"https://codeload.github.com/chronotope/chrono/tar.gz/{revision}", source)
        output = work / label
        output.mkdir()
        run("package-" + label, [f"{source}:/inputs/source.tar:ro", f"{output}:/output"],
            [*suite, "build", "Cargo.toml", "chrono"])
        artifacts[label] = output / "change.crate"
    if sha(artifacts["base"]) == sha(artifacts["candidate"]):
        raise ValueError("Identical base and candidate artifacts")
    release = work / "chrono-0.4.40.crate"
    fetch("https://static.crates.io/crates/chrono/chrono-0.4.40.crate", release, RELEASE_SHA)
    cases = [("base", original, artifacts["base"], True),
             ("candidate-1", original, artifacts["candidate"], False),
             ("candidate-2", original, artifacts["candidate"], False),
             ("release-before-fix", original, release, False),
             ("release-after-fix", fixed, release, True)]
    records = {}
    for name, source, crate, passes in cases:
        output = run(name, [f"{source}:/inputs/source.tar:ro", f"{crate}:/inputs/change.crate:ro"],
                     ["python3", "-c", CAPTURE], expected=0 if passes else 1)
        def marker(prefix):
            return json.loads(next(s[len(prefix):] for s in output.splitlines() if s.startswith(prefix)))
        package = marker("COMMITKIN_PACKAGE ")
        result = marker("COMMITKIN_RESULTS ")
        if package["installed"] != sha(crate) or package["artifact"] != sha(crate):
            raise ValueError(f"Wrong installed crate on {name}")
        version = "0.4.40" if name.startswith("release") else "0.4.39"
        if package["selected_version"] != version:
            raise ValueError(f"Wrong selected version on {name}")
        if passes:
            if result["passed"] <= 0 or result["failures"]:
                raise ValueError(result)
        elif (len(result["failures"]) != 1 or "src/temporal.rs:92:36: E0034" not in result["failures"][0]
              or "ChronoDateExt" not in output or "Datelike" not in output):
            raise ValueError(f"Unexpected compiler diagnostic: {result}")
        records[name] = {"package": package, "result": result}
    if records["candidate-1"] != records["candidate-2"]:
        raise ValueError("Inconsistent candidate failures")
    if len({r["package"]["dependencies"] for r in records.values()}) != 1:
        raise ValueError("Non-Chrono resolution differs across attempts")
    if records["base"]["result"] != records["release-after-fix"]["result"]:
        raise ValueError("The downstream fix did not restore the full suite")
    (logs / "summary.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Directory for the observed logs and summary")
    logs = parser.parse_args().output.resolve()
    logs.mkdir(parents=True, exist_ok=True)
    cache = "chrono-arrow-" + uuid.uuid4().hex
    subprocess.run(["docker", "volume", "create", cache], check=True, stdout=subprocess.DEVNULL)
    try:
        with tempfile.TemporaryDirectory() as directory:
            replay(Path(directory), logs, cache)
    finally:
        subprocess.run(["docker", "volume", "rm", cache], check=True, stdout=subprocess.DEVNULL)
