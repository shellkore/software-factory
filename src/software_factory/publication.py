"""Publish a reviewed sample tree. Only the host gets Git and GitHub access."""

import getpass
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from . import baseline, engineering, review
from .baseline import Blocked
from .contracts import Record, Role
from .workflow import Run


def approved_files(run: Run) -> dict[str, str]:
    if not run.pilot or not run.pilot.implement or run.stage != "complete" or not run.decisions:
        raise Blocked("A reviewed live build and final human approval are required")
    decision = run.decisions[-1]
    if not (
        run.approved("story", Role.WRITER)
        and run.approved("brief", Role.MANAGER)
        and decision.gate == "review"
        and decision.action == "approve"
        and decision.revision == len(run.history)
        and run.history[-1].document.role == Role.VALIDATOR
        and run.latest(Role.VERIFIER).revision in run.history[-1].inputs
        and run.profile.base == baseline.DIGEST
        and run.pilot.baseline.snapshot == baseline.DIGEST
        and run.pilot.baseline.image == baseline.IMAGE
    ):
        raise Blocked("Missing or stale approval")
    tree = review.reviewed_files(run.history)
    if (
        baseline.digest(tree) != decision.candidate
        or not run.model_copy(update={"stage": "review"}).ready()
    ):
        raise Blocked("The approved evidence is stale or incomplete")
    return tree


def export(run: Run, folder: Path) -> Path:
    files = approved_files(run)
    folder.mkdir(parents=True, exist_ok=False)
    patch = folder / "candidate.patch"
    patch.write_bytes(engineering.patch(files).encode())
    (folder / "review.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return patch


class Target(Record):
    repo: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}.git"

    def api(self, query: str = "", payload: dict | None = None):
        gh = os.environ.get("FACTORY_GH_BIN") or shutil.which("gh")
        if not gh:
            raise Blocked("Install GitHub CLI or set FACTORY_GH_BIN")
        args = [gh, "api", "--hostname", "github.com", f"repos/{self.repo}/pulls{query}"]
        if payload:
            args.extend(["--method", "POST", "--input", "-"])
        try:
            proc = subprocess.run(
                args,
                input=json.dumps(payload).encode() if payload else None,
                check=True,
                capture_output=True,
                timeout=60,
            )
            return json.loads(proc.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise Blocked(
                "GitHub operation uncertain. Check gh authentication and resume."
            ) from exc

    def lookup(self, branch: str):
        query = urlencode({"head": self.repo.split("/")[0] + ":" + branch, "state": "all"})
        found = self.api("?" + query)
        if not isinstance(found, list) or len(found) > 1:
            raise Blocked("Cannot uniquely identify a prior pull request")
        return found[0] if found else None


class Preview(Record):
    run_id: str
    repo: str
    candidate: str
    base: str
    head: str
    branch: str
    title: str
    body: str

    @property
    def approval(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def verify_pr(self, pr: dict) -> str:
        try:
            if (
                pr["draft"] is True
                and pr["state"] == "open"
                and pr["head"]["repo"]["full_name"].lower() == self.repo.lower()
                and pr["head"]["ref"] == self.branch
                and pr["head"]["sha"] == self.head
                and pr["base"]["ref"] == "main"
                and pr["base"]["sha"] == self.base
                and pr["title"] == self.title
                and pr["body"].replace("\r\n", "\n") == self.body
            ):
                return pr["html_url"]
        except KeyError, TypeError, AttributeError:
            pass
        raise Blocked("Existing pull request differs from the approved draft")


def git(folder: Path, *args: str, data: bytes | None = None, identity=None) -> str:
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "GIT_DIR",
            "GIT_INDEX_FILE",
            "GIT_WORK_TREE",
            "GIT_COMMON_DIR",
            "GIT_OBJECT_DIRECTORY",
        )
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    if identity:
        env.update(identity)
    try:
        result = subprocess.run(
            ["git", "-C", str(folder), *args],
            input=data,
            capture_output=True,
            timeout=90,
            check=True,
            env=env,
        )
        return result.stdout.decode().strip()
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise Blocked(f"Git {args[0]} failed. Inspect the target and resume safely.") from exc


def prepare(folder: Path, run: Run, target: Target, files: dict[str, str]) -> Preview:
    """Build the proposed commit in a temporary Git database without checking out remote code."""
    git(folder, "init", "--bare", "-q")
    git(folder, "fetch", "--quiet", "--depth=1", "--no-tags", target.url, "refs/heads/main")
    base = git(folder, "rev-parse", "FETCH_HEAD")
    original = baseline.read_sample()
    expected = {
        f"100644 blob {git(folder, 'hash-object', '--stdin', data=text.encode())}\t{name}"
        for name, text in original.items()
    }
    if set(git(folder, "ls-tree", "-r", base).splitlines()) != expected:
        raise Blocked("Target main must match exactly the three bundled sample files")
    git(folder, "read-tree", base)
    for path, content in files.items():
        if original.get(path) != content:
            blob = git(folder, "hash-object", "-w", "--stdin", data=content.encode())
            git(folder, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
    tree = git(folder, "write-tree")
    identity = {}
    for key in ("AUTHOR", "COMMITTER"):
        identity.update(
            {
                f"GIT_{key}_NAME": "Software Factory",
                f"GIT_{key}_EMAIL": "software-factory@users.noreply.github.com",
                f"GIT_{key}_DATE": run.decisions[-1].at.isoformat(timespec="seconds"),
            }
        )
    digest = baseline.digest(files)
    scope = "all filtered results" if run.scope == "all" else "the current page"
    title = f"Export {scope} as CSV"
    head = git(folder, "commit-tree", tree, "-p", base, "-m", title, identity=identity)
    evidence = run.latest(Role.VERIFIER).document.results
    body = (
        f"Pilot change for the bundled sample. Export {scope} in the selected order.\n\n"
        + "\n".join(f"- {e.criterion} passed via `{e.test}`" for e in evidence)
        + f"\n\nReviewed snapshot `{digest}`"
    )
    return Preview(
        run_id=run.id,
        repo=target.repo,
        candidate=digest,
        base=base,
        head=head,
        branch=f"factory/csv-{digest[:16]}-{head[:8]}",
        title=title,
        body=body,
    )


def remote_heads(folder: Path, target: Target, plan: Preview) -> str | None:
    branch = "refs/heads/" + plan.branch
    rows = git(folder, "ls-remote", target.url, "refs/heads/main", branch)
    refs = {ref: oid for oid, ref in (row.split() for row in rows.splitlines())}
    if refs.get("refs/heads/main") != plan.base:
        raise Blocked("Target base moved. Review a fresh preview.")
    head = refs.get(branch)
    if head and head != plan.head:
        raise Blocked("Conflicting remote branch. No overwrite allowed.")
    return head


def publish(
    run: Run, target: Target, db: Path, approval: str | None = None
) -> tuple[Preview, str | None]:
    files = approved_files(run)
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", target.repo):
        raise Blocked("Use a GitHub owner/repository name")
    with tempfile.TemporaryDirectory(prefix="factory-pr-") as tmp:
        folder = Path(tmp)
        plan = prepare(folder, run, target, files)
        if approval is None:
            return plan, None
        if approval != plan.approval:
            raise Blocked("Approval does not match this destination, base, candidate or PR text")
        with sqlite3.connect(db) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS draft_receipts(
                approval TEXT PRIMARY KEY, preview TEXT, actor TEXT, approved_at TEXT, url TEXT)""")
            conn.execute(
                "INSERT OR IGNORE INTO draft_receipts VALUES(?,?,?,?,NULL)",
                (
                    approval,
                    plan.model_dump_json(),
                    getpass.getuser(),
                    datetime.now(UTC).isoformat(),
                ),
            )
            conn.commit()
            saved = conn.execute(
                "SELECT url FROM draft_receipts WHERE approval=?", (approval,)
            ).fetchone()[0]
            branch = remote_heads(folder, target, plan)
            existing = target.lookup(plan.branch)
            if existing is None:
                if saved:
                    raise Blocked("Prior draft missing. Refusing to recreate it.")
                if not branch:
                    git(folder, "push", target.url, f"{plan.head}:refs/heads/{plan.branch}")
                if remote_heads(folder, target, plan) != plan.head:
                    raise Blocked("Pushed branch could not be confirmed")
                existing = target.api(
                    payload={
                        "title": plan.title,
                        "body": plan.body,
                        "head": plan.branch,
                        "base": "main",
                        "draft": True,
                    }
                )
            elif not branch:
                raise Blocked("Existing PR branch is missing")
            url = plan.verify_pr(existing)
            if saved and saved != url:
                raise Blocked("Remote receipt does not match previously recorded draft")
            conn.execute("UPDATE draft_receipts SET url=? WHERE approval=?", (url, approval))
            return plan, url
