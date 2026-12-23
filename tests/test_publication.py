"""Use an actual disposable Git remote and a simulated GitHub PR endpoint."""

import json
import sqlite3

import pytest
from test_engineering import approved, decide

from software_factory import baseline, publication, review
from software_factory.contracts import Role
from software_factory.publication import Target, git, publish


@pytest.fixture
def reviewed(monkeypatch):
    monkeypatch.setattr(baseline, "run_checks", lambda *a: None)
    built = decide(approved(monkeypatch)).advance().advance()
    return built.model_copy(update={"stage": Role.VERIFIER.value}).advance().advance()


def commit(folder, message):
    git(folder, "add", ".")
    git(
        folder,
        "-c",
        "user.email=pilot@example.invalid",
        "-c",
        "user.name=Pilot",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        message,
    )


@pytest.fixture
def target(tmp_path, monkeypatch):
    folder = tmp_path / "remote"
    folder.mkdir()
    git(folder, "init", "-b", "main", "-q")
    git(folder, "config", "core.autocrlf", "false")
    for name, text in baseline.read_sample().items():
        path = folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode())
    commit(folder, "sample")
    monkeypatch.setattr(Target, "url", property(lambda self: str(folder)))
    return Target(repo="example/pilot")


@pytest.mark.parametrize("autocrlf", ["true", "false"])
def test_export_applies_to_clean_sample_and_never_overwrites(reviewed, tmp_path, target, autocrlf):
    run = decide(reviewed)
    folder = tmp_path / "export"
    patch = publication.export(run, folder)
    with pytest.raises(FileExistsError):
        publication.export(run, folder)
    assert json.loads((folder / "review.json").read_bytes())["stage"] == "complete"
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--config", f"core.autocrlf={autocrlf}", target.url, str(work))
    git(work, "apply", "--check", str(patch))
    git(work, "apply", str(patch))
    for path, text in publication.approved_files(run).items():
        assert (work / path).read_text(encoding="utf-8") == text


def test_pr_requires_approval_and_recovers_from_lost_response(
    reviewed, tmp_path, target, monkeypatch
):
    db = tmp_path / "receipts.db"
    folder = tmp_path / "remote"
    before = git(folder, "show-ref")
    drafts = []

    def api(self, query="", payload=None):
        if not payload:
            assert "state=all" in query and "head=example" in query
            return drafts
        assert payload["draft"] is True and payload["base"] == "main"
        drafts.append(
            {
                **payload,
                "state": "open",
                "head": {
                    "ref": payload["head"],
                    "sha": git(folder, "rev-parse", payload["head"]),
                    "repo": {"full_name": self.repo},
                },
                "base": {"ref": "main", "sha": git(folder, "rev-parse", "main")},
                "html_url": "https://github.com/example/pilot/pull/1",
            }
        )
        raise baseline.Blocked("Lost response after creation")

    monkeypatch.setattr(Target, "api", api)
    with pytest.raises(baseline.Blocked):
        publish(reviewed, target, db)
    run = decide(reviewed)
    plan, url = publish(run, target, db)
    assert url is None
    for other, token in [(target, "stale"), (Target(repo="another/pilot"), plan.approval)]:
        with pytest.raises(baseline.Blocked):
            publish(run, other, db, token)
    assert not drafts and git(folder, "show-ref") == before
    with pytest.raises(baseline.Blocked, match="Lost response"):
        publish(run, target, db, plan.approval)
    assert len(drafts) == 1
    for _ in range(2):
        same, url = publish(run, target, db, plan.approval)
        assert same == plan and url == drafts[0]["html_url"]
    assert len(drafts) == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT url FROM draft_receipts").fetchall() == [(url,)]
    assert git(folder, "rev-parse", "main") == plan.base
    tree = review.reviewed_files(run.history)
    for name, content in tree.items():
        assert git(folder, "rev-parse", f"{plan.head}:{name}") == git(
            folder, "hash-object", "--stdin", data=content.encode()
        )
    drafts[0]["draft"] = False
    with pytest.raises(baseline.Blocked):
        publish(run, target, db, plan.approval)


def test_moved_base_and_conflicting_branch_fail_closed(reviewed, tmp_path, target):
    db = tmp_path / "state.db"
    run = decide(reviewed)
    folder = tmp_path / "remote"
    plan, _ = publish(run, target, db)
    git(folder, "branch", plan.branch, "main")
    with pytest.raises(baseline.Blocked, match="Conflicting"):
        publish(run, target, db, plan.approval)
    (folder / "unexpected").write_text("changed")
    commit(folder, "moved")
    with pytest.raises(baseline.Blocked, match="Target main"):
        publish(run, target, db, plan.approval)


def test_stale_candidate_or_decision_cannot_ship(reviewed):
    run = decide(reviewed)
    last = run.decisions[-1].model_copy(update={"candidate": "other"})
    with pytest.raises(baseline.Blocked):
        publication.approved_files(
            run.model_copy(update={"decisions": (*run.decisions[:-1], last)})
        )
    modified = run.history[-2].document.model_copy(update={"content": "changed"})
    h = run.history[-2].model_copy(update={"document": modified})
    with pytest.raises(baseline.Blocked):
        publication.approved_files(
            run.model_copy(update={"history": (*run.history[:-2], h, run.history[-1])})
        )


def test_final_candidate_needs_all_three_current_project_checks(reviewed):
    report = reviewed.latest(Role.VERIFIER)
    checks = report.document.checks
    for changed in (
        checks[1:],
        (*checks[:2], checks[2].model_copy(update={"candidate": "old"})),
        (*checks[:2], checks[2].model_copy(update={"exit_code": 1})),
    ):
        evidence = report.document.model_copy(update={"checks": changed})
        stale = report.model_copy(update={"document": evidence})
        history = (*reviewed.history[:-2], stale, reviewed.history[-1])
        assert not reviewed.model_copy(update={"history": history}).ready()
        with pytest.raises(baseline.Blocked):
            publication.approved_files(decide(reviewed).model_copy(update={"history": history}))
