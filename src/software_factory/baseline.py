"""The only input to the pilot is this reviewed, bundled sample."""

import hashlib
import json
import subprocess
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from .contracts import Record

SAMPLE = Path(__file__).parent / "sample"
FILES = ("server/results.py", "web/results.py", "test_baseline.py")
DIGEST = "6c064a0010199f4fce40c55e6b3cbc4490378feacaeb38f4f30381cb11ff864e"
IMAGE = "python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0"


class Baseline(Record):
    snapshot: str
    image: str
    tests: int


class Blocked(Exception):
    """Only operator-safe messages, never raw subprocess output."""


class CheckFailed(Blocked):
    """A check ran without a passing result."""


class CheckSkipped(CheckFailed):
    """The test harness reported missing or skipped evidence."""


def digest(files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def read_sample() -> dict[str, str]:
    files = {}
    for name in FILES:
        path = SAMPLE / name
        try:
            if not path.resolve().is_relative_to(SAMPLE.resolve()) or path.stat().st_size > 8192:
                raise Blocked("Unexpected sample path or size")
            files[name] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise Blocked("Cannot read the bundled sample") from exc
    if digest(files) != DIGEST:
        raise Blocked("Bundled sample changed. Refusing to run or transmit it.")
    return files


# stdin carries the verified snapshot. No bind mounts or host environment files.
BOOT = """
import json, pathlib, runpy, sys
files, script = json.load(sys.stdin)
for name, text in files.items():
    path = pathlib.Path('/work') / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding='utf8')
sys.path.insert(0, '/work')
runpy.run_path('/work/' + script, run_name='__main__')
"""


def run_checks(files: dict[str, str], timeout: int, script: str = "test_baseline.py") -> None:
    allowed = {*FILES, "database/001_results.sql", "acceptance/test_export.py", "_contract.py"}
    if (
        not set(files) <= allowed
        or script not in files
        or script not in {"test_baseline.py", "_contract.py", "acceptance/test_export.py"}
    ):
        raise Blocked("Unexpected file or check")
    name = f"factory-baseline-{uuid4().hex}"
    command = [
        "docker",
        "run",
        "--name",
        name,
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=128m",
        "--cpus=1",
        "--pids-limit=32",
        "--tmpfs=/work:rw,noexec,size=4m,mode=1777",
        "-i",
        IMAGE,
        "python",
        "-I",
        "-B",
        "-c",
        BOOT,
    ]
    try:
        proc = subprocess.run(
            command,
            check=False,
            input=json.dumps([files, script]).encode(),
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                ["docker", "rm", "-f", name], check=False, capture_output=True, timeout=10
            )
        raise Blocked("Isolated check timed out") from exc
    except OSError as exc:
        raise Blocked("Docker CLI unavailable") from exc
    if proc.returncode == 125:
        raise Blocked(f"Check the Docker engine and run docker pull {IMAGE}")
    if proc.returncode == 77:
        raise CheckSkipped("Isolated test did not provide evidence")
    if (
        proc.returncode
        or (script == "test_baseline.py" and b"Ran 3 tests" not in proc.stderr)
        or not proc.stderr.strip().endswith(b"OK")
    ):
        raise CheckFailed(f"Isolated check failed: {script}")


def check(timeout: int) -> Baseline:
    run_checks(read_sample(), timeout)
    return Baseline(snapshot=DIGEST, image=IMAGE, tests=3)
