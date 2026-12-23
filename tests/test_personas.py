"""Check role discovery, registration and strict handoff validation without inference."""

import json
import subprocess
import tomllib
from pathlib import Path
from shutil import copytree

import pytest
from typer.testing import CliRunner

from software_factory import baseline, codex, personas
from software_factory.cli import app
from software_factory.contracts import MODEL, Role


def test_seven_project_personas():
    names = {personas.agent_name(role) for role in Role}
    assert len(names) == 7
    assert names == {p.stem for p in personas.AGENTS.glob("*.toml")}
    listing = CliRunner().invoke(app, ["agents"])
    assert listing.exit_code == 0
    assert listing.output.count("live planning") == 3
    for role in Role:
        agent = personas.load_persona(role)
        assert agent.model == MODEL
        assert agent.name in listing.output
        assert agent.revision[:12] in listing.output


def test_editing_a_persona_changes_the_registered_role(tmp_path, monkeypatch):
    original = personas.load_persona(Role.WRITER)
    folder = copytree(personas.AGENTS, tmp_path / "agents")
    monkeypatch.setattr(personas, "AGENTS", folder)
    file = folder / "story-writer.toml"
    data = tomllib.loads(file.read_text(encoding="utf-8"))
    data["developer_instructions"] += "\nInclude a summary."
    file.write_text("\n".join(f"{key} = {json.dumps(value)}" for key, value in data.items()))
    changed = personas.load_persona(Role.WRITER)
    assert changed.revision != original.revision
    changed.register(tmp_path, "trial")
    settings = tomllib.loads((tmp_path / file.name).read_text(encoding="utf-8"))
    assert changed.developer_instructions in settings["developer_instructions"]
    assert settings["model"] == MODEL


@pytest.mark.parametrize("bad", [None, "name = [", "model", "name", "developer_instructions"])
def test_invalid_persona_stops_before_codex(tmp_path, monkeypatch, bad):
    source = personas.AGENTS / "researcher.toml"
    monkeypatch.setattr(personas, "AGENTS", tmp_path)
    target = tmp_path / source.name
    if bad == "name = [":
        target.write_text(bad)
    elif bad:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
        data[bad] = " " if bad == "developer_instructions" else "different"
        target.write_text("\n".join(f"{k} = {json.dumps(v)}" for k, v in data.items()))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("launched Codex"))
    with pytest.raises(baseline.Blocked):
        codex.invoke(Role.RESEARCHER, {}, 5)


def test_wrong_reference_cannot_be_accepted(monkeypatch):
    monkeypatch.setattr(codex, "executable", lambda: "codex")

    def fake(*args, **kwargs):
        assert Path(kwargs["cwd"]).is_dir()

    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(
        codex,
        "parse_events",
        lambda role, proc: (
            codex.Attempt(role=role, subagent_id="child"),
            '{"task_reference":"different"}',
        ),
    )
    attempt, output = codex.invoke(Role.RESEARCHER, {}, 5)
    assert attempt.problem and not output


def test_build_roles_cannot_cross_the_planning_boundary():
    for role in (Role.BACKEND, Role.FRONTEND, Role.VERIFIER, Role.VALIDATOR):
        with pytest.raises(baseline.Blocked):
            codex.invoke(role, {}, 1)
