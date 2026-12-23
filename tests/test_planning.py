"""Local planning tests using synthetic Codex JSONL and no external services."""

import json
import re
import subprocess
from pathlib import Path
from shutil import copytree

import pytest
from typer.testing import CliRunner

from software_factory import baseline, codex, demo, planning
from software_factory.cli import app
from software_factory.contracts import MODEL, Research, Role


def process(*events, returncode=0):
    data = "\n".join(json.dumps(e) for e in events).encode()
    return subprocess.CompletedProcess(["codex"], returncode, stdout=data, stderr=b"")


def response(text):
    return process(
        {"type": "thread.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
        {"type": "turn.completed", "usage": {"input_tokens": 42, "output_tokens": 21}},
    )


def research():
    return Research(
        observations=("server/results.py:list_results and web/results.py:render_results",),
        questions=("Export all matches or just this page?",),
    )


@pytest.fixture
def run_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "local.sqlite3"))
    monkeypatch.setenv("OPENAI_API_KEY", "must-never-be-forwarded")
    monkeypatch.setattr(codex, "executable", lambda: "codex")
    runner = CliRunner()

    def invoke(*args, ok=True):
        result = runner.invoke(app, list(args), catch_exceptions=False)
        assert result.exit_code == (0 if ok else 2), result.output
        return result.output

    return invoke


def test_local_agent_handoffs_and_isolation(monkeypatch, run_cli):
    turns = []

    def fake_run(args, **kwargs):
        if args[0] == "docker":
            assert "--network=none" in args and "--read-only" in args
            assert "--user=65534:65534" in args and "--cap-drop=ALL" in args
            assert "--mount" not in args and "-v" not in args
            assert json.loads(kwargs["input"]) == baseline.read_sample()
            return subprocess.CompletedProcess(args, 0, stderr=b"Ran 3 tests in 0.01s\nOK\n")
        assert args[:4] == ["codex", "exec", "--model", MODEL]
        assert "--ephemeral" in args and "--no-subagents" in args and "read-only" in args
        assert not kwargs.get("shell") and "OPENAI_API_KEY" not in kwargs["env"]
        assert not Path(kwargs["cwd"]).is_relative_to(Path.cwd())
        schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
        assert "role" not in schema["properties"]
        payload = json.loads(kwargs["input"].splitlines()[-1])
        turns.append(schema["title"])
        if len(turns) == 1:
            assert payload["source"] == baseline.read_sample()
            return response(research().model_dump_json())
        assert payload["operator_scope"] == "page"
        story = demo.write("page", None)
        if len(turns) == 2:
            assert "source" not in payload
            return response(story.model_dump_json())
        assert payload["story-writer"]["criteria"][0]["id"] == "AC-01"
        brief = demo.plan(story, "page").model_dump(mode="json")
        for task in brief["tasks"]:
            task["paths"] = [planning.ASSIGNMENTS[task["owner"]][0]]
        return response(json.dumps(brief))

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = run_cli("plan", "--budget", "3")
    rid = re.search(r"LOCAL CODEX \| (\w+)", result).group(1)

    def packet():
        return json.loads(run_cli("show", rid, "--json"))

    first = packet()
    assert first["gate"] == "question" and turns == ["Research"]
    run_cli("decide", rid, first["ticket"], "approve", ok=False)
    assert packet() == first
    run_cli("decide", rid, first["ticket"], "answer", "--scope", "page")
    assert turns == ["Research", "Story"]
    assert packet()["gate"] == "story"
    run_cli("decide", rid, packet()["ticket"], "approve")
    assert turns == ["Research", "Story", "Brief"]
    assert packet()["gate"] == "brief"
    run_cli("decide", rid, packet()["ticket"], "approve")
    run = packet()["run"]
    assert run["stage"] == "planned" and len(run["history"]) == 3
    assert run["history"][-1]["inputs"] == [1, 2]
    assert run["pilot"]["attempts"][-1]["usage"]["output_tokens"] == 21
    assert "must-never-be-forwarded" not in json.dumps(run)


def test_modified_sample_is_never_sent(tmp_path, monkeypatch, run_cli):
    root = tmp_path / "app"
    copytree(baseline.SAMPLE, root)
    monkeypatch.setattr(baseline, "SAMPLE", root)
    (root / ".env").write_text("private data")
    assert set(baseline.read_sample()) == set(baseline.FILES)
    (root / "web/results.py").write_text("unexpected change")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("launched a process"))
    run_cli("plan", "--budget", "3", ok=False)


def test_bad_baseline_stops_before_codex(monkeypatch, run_cli):
    def fail(args, **kwargs):
        assert args[0] == "docker"
        return process(returncode=1)

    monkeypatch.setattr(subprocess, "run", fail)
    run_cli("plan", "--budget", "3", ok=False)


def test_invalid_results_preserve_usage_and_require_explicit_retry(monkeypatch, run_cli):
    monkeypatch.setattr(
        baseline,
        "check",
        lambda _: baseline.Baseline(snapshot=baseline.DIGEST, image=baseline.IMAGE, tests=3),
    )
    outputs = iter([response("invalid"), response(research().model_dump_json())])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: next(outputs))
    result = run_cli("plan", "--budget", "1")
    rid = re.search(r"LOCAL CODEX \| (\w+)", result).group(1)

    def packet():
        return json.loads(run_cli("show", rid, "--json"))

    assert packet()["gate"] == "blocked"
    assert packet()["run"]["pilot"]["attempts"][0]["usage"]["input_tokens"] == 42
    run_cli("decide", rid, packet()["ticket"], "retry")
    assert packet()["gate"] == "budget"
    run_cli("decide", rid, packet()["ticket"], "extend", "--budget", "2")
    assert packet()["gate"] == "question"
    assert len(packet()["run"]["history"]) == 1


@pytest.mark.parametrize(
    "proc",
    [
        process({"type": "turn.failed"}, returncode=1),
        process({"type": "item.completed", "item": {"type": "command_execution"}}),
        process({"type": "turn.completed", "model": "other"}),
        process({"type": "turn.completed"}),
        process({"type": "item.completed", "item": {"type": "agent_message", "text": "partial"}}),
    ],
)
def test_no_fallback_on_bad_events(proc):
    with pytest.raises(baseline.Blocked):
        codex.parse_events(Role.RESEARCHER, proc)


def test_uncited_research_and_out_of_scope_tasks_rejected():
    with pytest.raises(baseline.Blocked):
        planning.check_research(demo.research())
    story = demo.write("all", None)
    with pytest.raises(baseline.Blocked):
        planning.check_tasks(demo.plan(story, "all"), planning.profile(3), story)


def test_timeout_does_not_expose_subprocess_data(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("codex", 1, stderr=b"sensitive stderr")

    monkeypatch.setattr(codex, "executable", lambda: "codex")
    monkeypatch.setattr(subprocess, "run", timeout)
    pilot = planning.Pilot(
        baseline=baseline.Baseline(snapshot=baseline.DIGEST, image=baseline.IMAGE, tests=3),
        timeout=1,
    )
    updated, result = pilot.produce(Role.RESEARCHER, planning.profile(1), "CSV", "all", ())
    assert updated.blocked and result is None
    assert "timed out" in updated.attempts[0].problem
    assert "sensitive" not in updated.model_dump_json()


def test_codex_binary_override_must_be_absolute(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_CODEX_BIN", "codex")
    with pytest.raises(baseline.Blocked):
        codex.executable()
    target = tmp_path / "codex"
    target.touch()
    monkeypatch.setenv("FACTORY_CODEX_BIN", str(target))
    assert codex.executable() == str(target)
