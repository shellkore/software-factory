"""Each CLI invocation closes the graph and reopens its SQLite checkpoints."""

import json
import re
import socket

import pytest
from typer.testing import CliRunner

from software_factory.cli import app
from software_factory.contracts import MODEL, Role
from software_factory.workflow import Run

runner = CliRunner()


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "state.sqlite3"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def deny(*args, **kwargs):
        pytest.fail("Unexpected network request in offline workflow")

    monkeypatch.setattr(socket.socket, "connect", deny)


def cli(*args, ok=True):
    result = runner.invoke(app, list(args), catch_exceptions=False)
    assert result.exit_code == (0 if ok else 2), result.output
    return result.output


def start(*args):
    output = cli("demo", *args)
    return re.search(r"OFFLINE DEMO \| (\w+) ", output).group(1)


def show(run_id):
    return json.loads(cli("show", run_id, "--json"))


def decide(run_id, *args, ok=True):
    ticket = show(run_id)["ticket"]
    return cli("decide", run_id, ticket, *args, ok=ok)


def test_full_run_across_restarts():
    rid = start()
    for gate, steps in [("story", 2), ("brief", 3), ("review", 7)]:
        packet = show(rid)
        assert packet["gate"] == gate
        assert len(packet["run"]["history"]) == steps
        cli("resume", rid)
        assert show(rid) == packet
        decide(rid, "approve")
    final = show(rid)
    assert final["ticket"] is None
    assert final["mode"] == "offline-demo"
    run = Run.model_validate(final["run"])
    assert run.stage == "complete"
    assert run.profile.model == MODEL == "gpt-6.3-astra"
    assert [h.document.role for h in run.history] == [
        role for role in Role if role != Role.DATABASE
    ]
    assert [d.revision for d in run.decisions] == [2, 3, 7]
    assert all(d.actor and d.at.tzinfo for d in run.decisions)
    assert run.history[-1].inputs == (2, 3, 4, 5, 6)
    assert "AC-01 PASS" in cli("show", rid)
    cli("decide", rid, packet["ticket"], "approve", ok=False)


def test_new_requirement_retires_old_ids_and_invalidates_both_approvals():
    rid = start("--budget", "14")
    decide(rid, "approve")
    decide(rid, "approve")
    original = show(rid)
    decide(rid, "revise", "--scope", "page", "--comment", "Visible page only")
    revised = show(rid)
    assert revised["gate"] == "story"
    assert revised["run"]["history"][:-1] == original["run"]["history"]
    new_story = revised["run"]["history"][-1]["document"]
    assert new_story["replaces"] == ["AC-01"]
    assert "20 rows" in new_story["criteria"][0]["expected"]
    cli("decide", rid, original["ticket"], "approve", ok=False)
    assert show(rid) == revised
    decide(rid, "approve")
    assert show(rid)["gate"] == "brief"
    decide(rid, "approve")
    packet = Run.model_validate(show(rid)["run"])
    assert packet.ready()
    assert packet.history[-2].document.results[0].criterion == "AC-04"
    assert packet.history[-1].inputs == (8, 9, 10, 11, 12)


def test_budget_is_a_separate_pause_and_cannot_authorize_a_build():
    rid = start("--budget", "2")
    decide(rid, "approve")
    pause = show(rid)
    assert pause["gate"] == "budget"
    decide(rid, "approve", ok=False)
    decide(rid, "extend", "--budget", "2", ok=False)
    assert show(rid) == pause
    decide(rid, "extend", "--budget", "7")
    assert show(rid)["gate"] == "brief"
    assert len(show(rid)["run"]["history"]) == 3
    decide(rid, "cancel")
    assert show(rid)["run"]["stage"] == "cancelled"
    cli("resume", rid)
    assert len(show(rid)["run"]["history"]) == 3


def test_failed_evidence_blocks_final_approval():
    rid = start("--short-export")
    decide(rid, "approve")
    output = decide(rid, "approve")
    assert "AC-01 FAIL" in output and "blocking AC-01 -> backend" in output
    blocked = show(rid)
    decide(rid, "approve", ok=False)
    assert show(rid) == blocked
    decide(rid, "cancel")


def test_runs_are_isolated():
    a, b = start(), start()
    other = show(b)
    cli("decide", a, other["ticket"], "approve", ok=False)
    decide(a, "approve")
    assert show(b) == other
    cli("show", "unknown", ok=False)


def test_build_requires_current_brief_even_after_replanning():
    rid = start()
    decide(rid, "approve")
    first = Run.model_validate(show(rid)["run"])
    with pytest.raises(ValueError, match="Brief approval"):
        first.model_copy(update={"stage": "backend"}).advance()
    decide(rid, "approve")
    decide(rid, "revise", "--scope", "page")
    decide(rid, "extend", "--budget", "8")
    decide(rid, "approve")
    # The new story has been approved, but the budget ran out before a new brief.
    paused = Run.model_validate(show(rid)["run"])
    assert paused.waiting == "budget"
    assert paused.approved("story", Role.WRITER)
    assert not paused.approved("brief", Role.MANAGER)
