"""Opt-in acceptance exercise. Only the pinned synthetic app, never a user's run."""

import json
import os
import re

import pytest
from typer.testing import CliRunner

from software_factory import baseline
from software_factory.cli import app


@pytest.mark.skipif(
    os.getenv("FACTORY_LIVE_TEST") != "1" and os.getenv("FACTORY_LIVE_BUILD") != "1",
    reason="uses Docker and signed-in Codex",
)
def test_live_planning(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "pilot.sqlite3"))
    monkeypatch.setattr("getpass.getuser", lambda: "synthetic-test-operator")
    before = baseline.read_sample()
    runner = CliRunner()

    def invoke(*args):
        result = runner.invoke(app, list(args), catch_exceptions=False)
        assert result.exit_code == 0, result.output
        return result.output

    build = os.getenv("FACTORY_LIVE_BUILD") == "1"
    first = invoke("build", "--budget", "5") if build else invoke("plan", "--budget", "3")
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
    assert all(a["usage"]["input_tokens"] > 0 for a in run["pilot"]["attempts"])
    children = {a["subagent_id"] for a in run["pilot"]["attempts"]}
    assert len(children) == len(roles) and None not in children
    assert all(a["persona_revision"] for a in run["pilot"]["attempts"])
    assert baseline.read_sample() == before
