"""Opt-in acceptance exercise. Only the pinned synthetic app, never a user's run."""

import json
import os
import re

import pytest
from typer.testing import CliRunner

from software_factory import baseline
from software_factory.cli import app


@pytest.mark.skipif(
    not any(
        os.getenv(key) == "1"
        for key in ("FACTORY_LIVE_TEST", "FACTORY_LIVE_BUILD", "FACTORY_LIVE_REVIEW")
    ),
    reason="uses Docker and signed-in Codex",
)
def test_live_pilot(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "pilot.sqlite3"))
    monkeypatch.setattr("getpass.getuser", lambda: "synthetic-test-operator")
    before = baseline.read_sample()
    runner = CliRunner()

    def invoke(*args):
        result = runner.invoke(app, list(args), catch_exceptions=False)
        assert result.exit_code == 0, result.output
        return result.output

    review = os.getenv("FACTORY_LIVE_REVIEW") == "1"
    build = review or os.getenv("FACTORY_LIVE_BUILD") == "1"
    first = (
        invoke("build", "--budget", "13" if review else "5")
        if build
        else invoke("plan", "--budget", "3")
    )
    run_id = re.search(r"LOCAL CODEX \| (\w+) ", first).group(1)
    for gate, args in (
        ("question", ("answer", "--scope", "all")),
        ("story", ("approve",)),
        ("brief", ("approve",)),
    ):
        packet = json.loads(invoke("show", run_id, "--json"))
        last = packet["run"]["pilot"]["attempts"][-1]
        assert packet["gate"] == gate, (last["role"], last["problem"])
        invoke("decide", run_id, packet["ticket"], *args)
    run = json.loads(invoke("show", run_id, "--json"))["run"]
    assert run["stage"] == ("built" if build else "planned"), run["pilot"]["attempts"][-1][
        "problem"
    ]
    roles = ["researcher", "story-writer", "project-manager"]
    if build:
        roles.extend(["backend", "frontend"])
        assert run["history"][-1]["document"]["checks"] == ["baseline", "ui-tests"]
    assert [h["document"]["role"] for h in run["history"]] == roles
    if review:
        invoke("verify", run_id)
        packet = json.loads(invoke("show", run_id, "--json"))
        run = packet["run"]
        assert packet["gate"] == "review", run["pilot"]["attempts"][-1]["problem"]
        roles.extend(h["document"]["role"] for h in run["history"][5:])
        assert roles[5:7] == ["test-verifier", "validator"]
        evidence = run["history"][-2]["document"]
        assert all(r["result"] == "pass" for r in evidence["results"])
        assert len(evidence["checks"]) == 3
        assert all(c["candidate"] == evidence["candidate"] for c in evidence["checks"])
        invoke("decide", run_id, packet["ticket"], "approve")
        invoke("export", run_id, str(tmp_path / "export"))
        assert (tmp_path / "export" / "candidate.patch").is_file()
    assert all(a["usage"]["input_tokens"] > 0 for a in run["pilot"]["attempts"])
    children = {a["subagent_id"] for a in run["pilot"]["attempts"]}
    assert len(children) == len(roles) and None not in children
    assert all(a["persona_revision"] for a in run["pilot"]["attempts"])
    assert baseline.read_sample() == before
