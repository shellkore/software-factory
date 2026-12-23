import pytest
from pydantic import ValidationError

from software_factory import demo
from software_factory.contracts import ProjectProfile, Role
from software_factory.workflow import Run


@pytest.mark.parametrize(
    "path",
    [
        "../file",
        "web/results",
        "server/../web",
        "server/.env",
        "server/secrets/key",
        "server//file",
        "server/./file",
        "server/dir\\file",
        "/server/file",
        "server/file:stream",
    ],
)
def test_paths_stay_in_scope(path):
    profile = demo.profile(7)
    assert not profile.permits(Role.BACKEND, path)
    assert profile.permits(Role.BACKEND, "server/export")
    assert not profile.permits(Role.RESEARCHER, "server/export")


def test_profile_fixes_model_and_rejects_undeclared_fields():
    profile = demo.profile(7).model_dump()
    for invalid in ({"model": "fallback"}, {"api_key": "example"}, {"budget": 0}):
        with pytest.raises(ValidationError):
            ProjectProfile.model_validate(profile | invalid)


def test_brief_and_change_require_scope_and_contract_match():
    profile = demo.profile(7)
    story = demo.write("all", None)
    brief = demo.plan(story, "all")
    brief.check_scope(profile, story)
    with pytest.raises(ValueError):
        brief.check_scope(profile, demo.write("page", story))
    with pytest.raises(ValueError):
        brief.check_scope(profile.model_copy(update={"backend": "other"}), story)
    change = demo.build(Role.BACKEND, brief)
    for invalid in ({"interface": "undocumented"}, {"paths": ("server/extra",)}):
        with pytest.raises(ValueError):
            change.model_copy(update=invalid).check_scope(brief)


def test_stale_and_incomplete_evidence():
    story = demo.write("all", None)
    report = demo.verify(story, "all", "candidate-1", False)
    with pytest.raises(ValueError):
        report.check_coverage(story, "candidate-2")
    for bad in (report.results[1:], report.results + report.results[:1]):
        with pytest.raises(ValueError):
            report.model_copy(update={"results": bad}).check_coverage(story, "candidate-1")


def test_no_work_can_run_at_a_human_checkpoint():
    run = Run(id="fixture", profile=demo.profile(7)).advance().advance()
    with pytest.raises(ValueError):
        run.advance()
    with pytest.raises(ValueError, match="Story approval"):
        run.model_copy(update={"stage": "backend"}).advance()
