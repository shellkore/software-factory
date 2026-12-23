"""Validated agent handoffs for the bundled CSV application."""

import re
from typing import Self

from pydantic import PositiveInt

from . import baseline, codex, engineering, review
from .baseline import Baseline, Blocked
from .codex import Attempt
from .contracts import (
    AcceptanceTests,
    Brief,
    Handoff,
    ProjectProfile,
    Proposal,
    Record,
    Research,
    Review,
    Role,
    Scope,
    Story,
)

ASSIGNMENTS = {
    Role.BACKEND: ("server/results.py", "service-tests"),
    Role.FRONTEND: ("web/results.py", "ui-tests"),
    Role.VERIFIER: ("acceptance/test_export.py", "csv-tests"),
}


def profile(budget: int) -> ProjectProfile:
    return ProjectProfile(
        repository="bundled/filtered-results",
        base=baseline.DIGEST,
        budget=budget,
        backend="server",
        frontend="web",
        acceptance="acceptance",
        checks=tuple(check for _, check in ASSIGNMENTS.values()),
        excluded=(".env", ".git", "secrets"),
    )


def check_research(doc: Research):
    notes = " ".join(doc.observations)
    question = " ".join(doc.questions).lower()
    if not all(
        cite in notes
        for cite in ("server/results.py:list_results", "web/results.py:render_results")
    ):
        raise Blocked("Research must cite the bundled list and rendering functions")
    if len(doc.questions) != 1 or "all" not in question or "page" not in question:
        raise Blocked("Research must ask about all matches versus the visible page")


def check_tasks(doc: Brief, project: ProjectProfile, story: Story):
    doc.check_scope(project, story)
    if len(doc.tasks) != 3 or {task.owner for task in doc.tasks} != ASSIGNMENTS.keys():
        raise Blocked("Each assignment needs one task")
    for task in doc.tasks:
        path, check = ASSIGNMENTS[task.owner]
        if task.paths != (path,) or task.check != check:
            raise Blocked("A proposed task does not match its approved file and check")
        if task.owner == Role.VERIFIER and set(task.criteria) != {c.id for c in story.criteria}:
            raise Blocked("Verification must cover every criterion")


class Pilot(Record):
    baseline: Baseline
    timeout: PositiveInt
    attempts: tuple[Attempt, ...] = ()
    blocked: bool = False
    implement: bool = False

    def produce(
        self,
        role: Role,
        project: ProjectProfile,
        request: str,
        scope: Scope,
        history: tuple[Handoff, ...],
    ) -> tuple[Self, Handoff | None]:
        current = {h.document.role: h for h in history}
        context: dict[str, object] = {"request": request}
        inputs = []
        for source in (Role.RESEARCHER, Role.WRITER):
            if source in current:
                ref = current[source]
                inputs.append(ref.revision)
                context[source.value] = ref.document.model_dump(mode="json")
        attempt = Attempt(role=role)
        try:
            if self.baseline.snapshot != project.base or project.base != baseline.DIGEST:
                raise Blocked("Source no longer matches the baseline")
            files = baseline.read_sample()
            if role == Role.RESEARCHER:
                context["source"] = files
            else:
                context["operator_scope"] = scope
            if role == Role.WRITER:
                retired = ()
                if Role.WRITER in current:
                    previous = current[Role.WRITER].document
                    retired = (*previous.replaces, previous.criteria[0].id)
                ids = (f"AC-{3 + len(retired):02}" if retired else "AC-01", "AC-02", "AC-03")
                context["criterion_ids"] = ids
            elif role == Role.MANAGER:
                context["source"] = files
                context["owner_to_file_and_check"] = ASSIGNMENTS
                if self.implement:
                    context["required_interface"] = engineering.interface(scope)
            elif role in (Role.BACKEND, Role.FRONTEND, Role.VERIFIER, Role.VALIDATOR):
                brief = current[Role.MANAGER]
                current = {
                    k: v
                    for k, v in current.items()
                    if k in (Role.RESEARCHER, Role.WRITER, Role.MANAGER)
                    or v.revision > brief.revision
                }
                check_tasks(brief.document, project, current[Role.WRITER].document)
                inputs.append(brief.revision)
                files = engineering.snapshot(history)
                context.update(
                    source=files,
                    approved_brief=brief.document.model_dump(mode="json"),
                )
                if role in ASSIGNMENTS:
                    context["assigned_file"] = ASSIGNMENTS[role][0]
                for owner in (Role.BACKEND, Role.FRONTEND):
                    if owner not in current:
                        continue
                    change = current[owner]
                    change.document.check_scope(brief.document)
                    inputs.append(change.revision)
                    context[owner.value] = change.document.model_dump(
                        mode="json", exclude={"content"}
                    )
                if role == Role.VALIDATOR:
                    files = review.reviewed_files(history)
                    report = current[Role.VERIFIER]
                    inputs.append(report.revision)
                    context.update(
                        source=files,
                        diff=engineering.patch(files),
                        evidence=report.document.model_dump(mode="json", exclude={"content"}),
                    )
                elif Role.VALIDATOR in current:
                    prior = current[Role.VALIDATOR]
                    inputs.append(prior.revision)
                    context["review"] = prior.document.model_dump(mode="json")
                    if role == Role.VERIFIER:
                        context["previous_tests"] = current[Role.VERIFIER].document.content
            attempt, text = codex.invoke(role, context, self.timeout)
            if attempt.problem:
                raise Blocked(attempt.problem)
            doc = codex.OUTPUTS[role].model_validate_json(text)
            if isinstance(doc, Research):
                check_research(doc)
            elif isinstance(doc, Story):
                if tuple(c.id for c in doc.criteria) != ids:
                    raise Blocked("Story used incorrect criterion IDs")
                count = "300" if scope == "all" else "20"
                if not re.search(rf"\b{count}\b", doc.criteria[0].expected):
                    raise Blocked("Story omitted the selected export size")
                if retired and previous.criteria[1:] != doc.criteria[1:]:
                    raise Blocked("Story changed requirements outside the requested revision")
                doc = doc.model_copy(update={"replaces": retired})
            elif isinstance(doc, Brief):
                check_tasks(doc, project, current[Role.WRITER].document)
                if self.implement and doc.interface != engineering.interface(scope):
                    raise Blocked("Brief differs from the sample interface")
            elif isinstance(doc, Proposal):
                doc = engineering.accept(
                    role, doc, project, brief.document, scope, files, self.timeout
                )
            elif isinstance(doc, AcceptanceTests):
                doc = review.verify(
                    doc,
                    project,
                    current[Role.WRITER].document,
                    brief.document,
                    files,
                    scope,
                    self.timeout,
                )
            elif isinstance(doc, Review):
                doc = review.validate(doc, report.document, current[Role.WRITER].document, files)
            handoff = Handoff(revision=len(history) + 1, inputs=tuple(inputs), document=doc)
        except (Blocked, ValueError) as exc:
            reason = (
                str(exc) if isinstance(exc, Blocked) else "Invalid or out-of-scope agent output"
            )
            attempt = attempt.model_copy(update={"problem": reason})
            handoff = None
        return self.model_copy(
            update={
                "attempts": (*self.attempts, attempt),
                "blocked": handoff is None,
            }
        ), handoff
