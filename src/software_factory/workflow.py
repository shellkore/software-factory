"""Checkpointed offline walkthrough and local Codex workflow."""

from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import baseline, demo, engineering, review
from .contracts import (
    Brief,
    Decision,
    Document,
    Handoff,
    ProjectProfile,
    Record,
    Role,
    Scope,
    Story,
    Validation,
    Verification,
)
from .planning import Pilot
from .product import ProductRun

BUILD_PATH = (
    Role.RESEARCHER,
    "question",
    Role.WRITER,
    "story",
    Role.MANAGER,
    "brief",
    Role.BACKEND,
    Role.FRONTEND,
    "built",
    Role.VERIFIER,
    Role.VALIDATOR,
    "review",
    "complete",
)
PLAN_PATH = (*BUILD_PATH[: BUILD_PATH.index("brief") + 1], "planned")
DEMO_PATH = tuple(step for step in BUILD_PATH if step not in ("question", "built"))


class Run(Record):
    id: str
    label: str = ""
    profile: ProjectProfile
    request: str = "Let users export filtered results as CSV."
    short_export: bool = False
    stage: str = Role.RESEARCHER.value
    history: tuple[Handoff, ...] = ()
    decisions: tuple[Decision, ...] = ()
    pilot: Pilot | None = None

    @property
    def path(self) -> tuple[str, ...]:
        """Normal route shared by the coordinator and the run diagram."""
        if not self.pilot:
            return DEMO_PATH
        if not self.pilot.implement:
            return PLAN_PATH
        if self.profile.database:
            i = BUILD_PATH.index(Role.BACKEND)
            return (*BUILD_PATH[:i], Role.DATABASE, *BUILD_PATH[i:])
        return BUILD_PATH

    def ready_engineers(self) -> tuple[Role, ...]:
        brief = self.latest(Role.MANAGER).document
        build = engineering.current_build(self.history)
        if any(h.document.role == Role.VALIDATOR for h in build):
            return (Role(self.stage),) if self.stage in engineering.PATHS else ()
        done = {h.document.role for h in build}
        dependencies = {task.owner: task.depends_on for task in brief.tasks}
        return tuple(
            role
            for role in engineering.PATHS
            if role in dependencies and role not in done and set(dependencies[role]) <= done
        )

    def next_step(self) -> str:
        if self.stage == "brief":
            if self.pilot and not self.pilot.implement:
                return "planned"
            return self.ready_engineers()[0].value
        return str(self.path[self.path.index(self.stage) + 1])

    @property
    def revision(self):
        return len(self.history)

    @property
    def used(self) -> int:
        return len(self.pilot.attempts) if self.pilot else len(self.history)

    @property
    def scope(self) -> Scope:
        return next((d.scope for d in reversed(self.decisions) if d.scope), "all")

    @property
    def budget(self) -> int:
        return next((d.budget for d in reversed(self.decisions) if d.budget), self.profile.budget)

    @property
    def waiting(self) -> str | None:
        if self.pilot and self.pilot.blocked and self.stage != "cancelled":
            return "blocked"
        if self.stage in ("story", "brief", "review", "question"):
            return self.stage
        if self.stage in Role and self.used >= self.budget:
            return "budget"
        return None

    def latest(self, role: Role) -> Handoff:
        return next(h for h in reversed(self.history) if h.document.role == role)

    def approved(self, gate: str, role: Role) -> bool:
        latest = next((h for h in reversed(self.history) if h.document.role == role), None)
        if latest is None:
            return False
        if role == Role.MANAGER and self.latest(Role.WRITER).revision not in latest.inputs:
            return False
        return any(
            d.gate == gate and d.revision == latest.revision and d.action == "approve"
            for d in self.decisions
        )

    def ready(self) -> bool:
        if self.stage != "review":
            return False
        report = self.latest(Role.VERIFIER).document
        validation = self.latest(Role.VALIDATOR).document
        story = self.latest(Role.WRITER).document
        assert isinstance(report, Verification) and isinstance(validation, Validation)
        assert isinstance(story, Story)
        report.check_coverage(story, self.candidate())
        return (
            validation.candidate == report.candidate
            and (
                not self.pilot
                or (
                    review.checks_passed(report)
                    and self.latest(Role.VERIFIER).revision in self.latest(Role.VALIDATOR).inputs
                )
            )
            and all(e.result == "pass" for e in report.results)
            and not any(f.severity == "blocking" for f in validation.findings)
        )

    def candidate(self) -> str:
        if self.pilot:
            return baseline.digest(review.reviewed_files(self.history))
        return f"{self.id}/simulated-{self.latest(Role.FRONTEND).revision}"

    def decide(self, decision: Decision) -> Run:
        if decision.gate != self.waiting or decision.revision != len(self.history):
            raise ValueError("Decision does not match the pending revision")
        stage = self.stage
        pilot = self.pilot
        if decision.action != "extend" and decision.budget is not None:
            raise ValueError("Only extend accepts a budget")
        if decision.action not in ("revise", "answer") and decision.scope is not None:
            raise ValueError("Only revise and answer accept a scope")
        if decision.action == "cancel":
            stage = "cancelled"
        elif self.waiting == "blocked":
            if decision.action != "retry" or not pilot:
                raise ValueError("Retry the blocked step or cancel")
            pilot = pilot.model_copy(update={"blocked": False})
        elif self.waiting == "question":
            if decision.action != "answer" or not decision.scope:
                raise ValueError("Answer the pagination question with --scope all or page")
            stage = self.next_step()
        elif self.waiting == "budget":
            if decision.action != "extend" or (decision.budget or 0) <= self.budget:
                raise ValueError("Extend the total budget above the current limit or cancel")
        elif decision.action == "revise":
            if not decision.scope or decision.scope == self.scope:
                raise ValueError("Choose a different export scope (all or page)")
            stage = Role.WRITER.value
            if pilot:
                pilot = pilot.model_copy(update={"optimization": None})
        elif decision.action == "approve":
            if self.stage == "review" and not self.ready():
                raise ValueError("Review blocked by failed or missing evidence")
            if pilot and self.stage == "review":
                decision = decision.model_copy(update={"candidate": self.candidate()})
            stage = self.next_step()
        else:
            raise ValueError("Expected approve, revise or cancel")
        return self.model_copy(
            update={"stage": str(stage), "decisions": (*self.decisions, decision), "pilot": pilot}
        )

    def _produce(self, role: Role, inputs: list[int]) -> Document:
        def read(source: Role) -> Document:
            handoff = self.latest(source)
            inputs.append(handoff.revision)
            return handoff.document

        if role == Role.RESEARCHER:
            return demo.research()
        if role == Role.WRITER:
            read(Role.RESEARCHER)
            old = read(Role.WRITER) if any(h.document.role == role for h in self.history) else None
            assert old is None or isinstance(old, Story)
            return demo.write(self.scope, old)

        if not self.approved("story", Role.WRITER):
            raise ValueError("Story approval required")
        story = read(Role.WRITER)
        assert isinstance(story, Story)
        if role == Role.MANAGER:
            read(Role.RESEARCHER)
            plan = demo.plan(story, self.scope)
            plan.check_scope(self.profile, story)
            return plan

        if not self.approved("brief", Role.MANAGER):
            raise ValueError("Brief approval required")
        brief = read(Role.MANAGER)
        assert isinstance(brief, Brief)
        if role in (Role.BACKEND, Role.FRONTEND):
            for dependency in next(t.depends_on for t in brief.tasks if t.owner == role):
                read(dependency)
            change = demo.build(role, brief)
            change.check_scope(brief)
            return change

        read(Role.BACKEND)
        read(Role.FRONTEND)
        if role == Role.VERIFIER:
            evidence = demo.verify(story, self.scope, self.candidate(), self.short_export)
            evidence.check_coverage(story, self.candidate())
            return evidence
        report = read(Role.VERIFIER)
        assert isinstance(report, Verification)
        return demo.validate(report)

    def engineer_batch(self) -> Run:
        """Fan out from one immutable checkpoint. Commit results in stable owner order."""
        roles = self.ready_engineers()[: self.budget - self.used]
        if not roles or self.stage not in self.ready_engineers():
            raise ValueError("Engineering dependencies not satisfied")

        def work(role):
            if self.pilot:
                return self.pilot.produce(
                    role, self.profile, self.request, self.scope, self.history
                )
            inputs = []
            doc = self._produce(role, inputs)
            return None, Handoff(revision=1, inputs=tuple(inputs), document=doc)

        pilot = self.pilot
        history = self.history
        repairing = any(
            h.document.role == Role.VALIDATOR for h in engineering.current_build(history)
        )
        failed = None
        with ThreadPoolExecutor(max_workers=len(roles)) as pool:
            for role, (result, handoff) in zip(roles, pool.map(work, roles), strict=True):
                if pilot:
                    attempt = result.attempts[-1]
                    if role == Role.DATABASE:
                        pilot = pilot.model_copy(update={"optimization": result.optimization})
                    if handoff and history != self.history:
                        # Both checks ran against the original snapshot. Verify their union.
                        files = engineering.snapshot(history) | {
                            engineering.PATHS[role]: handoff.document.content
                        }
                        try:
                            baseline.run_checks(files, pilot.timeout)
                            if {Role.BACKEND, Role.FRONTEND} <= {
                                h.document.role for h in engineering.current_build(history)
                            } | {role}:
                                engineering.check_contract(files, self.scope, True, pilot.timeout)
                            change = handoff.document.model_copy(
                                update={"candidate": baseline.digest(files)}
                            )
                            handoff = handoff.model_copy(update={"document": change})
                        except baseline.Blocked as exc:
                            attempt = attempt.model_copy(update={"problem": str(exc)})
                            handoff = None
                    pilot = pilot.model_copy(update={"attempts": (*pilot.attempts, attempt)})
                    if attempt.problem:
                        failed = failed or role
                if handoff:
                    history = (*history, handoff.model_copy(update={"revision": len(history) + 1}))
        if pilot:
            pilot = pilot.model_copy(update={"blocked": bool(failed)})
        updated = self.model_copy(update={"pilot": pilot, "history": history})
        if failed:
            stage = failed.value
        elif repairing:
            stage = Role.VERIFIER.value if history != self.history else self.stage
        elif remaining := updated.ready_engineers():
            stage = remaining[0].value
        else:
            stage = "built" if pilot else Role.VERIFIER.value
        return updated.model_copy(update={"stage": stage})

    def advance(self) -> Run:
        if self.waiting or self.stage not in Role:
            raise ValueError("No agent is authorized to run")
        role = Role(self.stage)
        if role in engineering.PATHS:
            if not self.pilot:
                if not self.approved("story", Role.WRITER):
                    raise ValueError("Story approval required")
                if not self.approved("brief", Role.MANAGER):
                    raise ValueError("Brief approval required")
            if (
                (self.pilot and not self.pilot.implement)
                or not self.approved("story", Role.WRITER)
                or not self.approved("brief", Role.MANAGER)
            ):
                raise ValueError("An approved build brief is required")
            return self.engineer_batch()
        if self.pilot:
            if role in (Role.VERIFIER, Role.VALIDATOR):
                if not (
                    self.pilot.implement
                    and self.approved("story", Role.WRITER)
                    and self.approved("brief", Role.MANAGER)
                ):
                    raise ValueError("An approved build brief is required")
            elif role not in (Role.RESEARCHER, Role.WRITER, Role.MANAGER):
                raise ValueError("Unexpected pilot stage")
            if role == Role.WRITER and not any(d.action == "answer" for d in self.decisions):
                raise ValueError("Pagination decision required")
            if role == Role.MANAGER and not self.approved("story", Role.WRITER):
                raise ValueError("Story approval required")
            pilot, handoff = self.pilot.produce(
                role, self.profile, self.request, self.scope, self.history
            )
            if not handoff:
                return self.model_copy(update={"pilot": pilot})
            history = (*self.history, handoff)
            stage = self.next_step()
            if role == Role.VALIDATOR:
                stage = review.next_stage(history)
                if stage == Role.DATABASE:
                    pilot = pilot.model_copy(update={"optimization": None})
            return self.model_copy(
                update={
                    "pilot": pilot,
                    "history": history,
                    "stage": stage,
                }
            )
        inputs: list[int] = []
        doc = self._produce(role, inputs)
        if doc.role != role:
            raise ValueError("Unexpected role for this handoff")
        handoff = Handoff(revision=len(self.history) + 1, inputs=tuple(inputs), document=doc)
        return self.model_copy(
            update={
                "stage": self.next_step(),
                "history": (*self.history, handoff),
            }
        )


class State(TypedDict):
    run: dict


def load_run(raw: dict) -> Run | ProductRun:
    return (ProductRun if raw.get("kind") == "product" else Run).model_validate(raw)


def route(state: State) -> str:
    run = load_run(state["run"])
    if run.waiting:
        return "operator"
    return END if run.stage in ("complete", "cancelled", "planned", "built") else run.stage


def agent(state: State) -> State:
    return {"run": load_run(state["run"]).advance().model_dump(mode="json")}


def operator(state: State) -> State:
    run = load_run(state["run"])
    answer = interrupt({"gate": run.waiting, "revision": run.revision})
    return {"run": run.decide(Decision.model_validate(answer)).model_dump(mode="json")}


def workflow(checkpointer):
    graph = StateGraph(State)
    graph.add_node("operator", operator)
    for role in Role:
        graph.add_node(role.value, agent)
    for source in (START, "operator", *[r.value for r in Role]):
        graph.add_conditional_edges(source, route)
    return graph.compile(checkpointer=checkpointer)
