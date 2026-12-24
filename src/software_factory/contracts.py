"""Versioned records exchanged by the coordinator. All paths are repository-relative."""

from datetime import datetime
from enum import StrEnum
from graphlib import TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, model_validator

MODEL = "gpt-6.3-astra"
type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
type Scope = Literal["all", "page"]


class Role(StrEnum):
    RESEARCHER = "researcher"
    WRITER = "story-writer"
    MANAGER = "project-manager"
    BACKEND = "backend"
    FRONTEND = "frontend"
    VERIFIER = "test-verifier"
    VALIDATOR = "validator"
    DATABASE = "database"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProjectProfile(Record):
    repository: Text
    base: Text
    model: Literal["gpt-6.3-astra"] = MODEL
    database: Text | None = None
    backend: Text
    frontend: Text
    acceptance: Text
    checks: tuple[Text, ...] = Field(min_length=1)
    excluded: tuple[Text, ...]
    budget: PositiveInt

    def permits(self, role: Role, path: str) -> bool:
        root = {
            Role.DATABASE: self.database,
            Role.BACKEND: self.backend,
            Role.FRONTEND: self.frontend,
            Role.VERIFIER: self.acceptance,
        }.get(role)
        # Logical scope for proposed paths. No filesystem operations in the demo.
        parts = path.split("/")
        return bool(
            root
            and len(parts) > 1
            and parts[0] == root
            and not any(
                p.rstrip(" .") != p or not p or p.casefold() in self.excluded for p in parts
            )
            and not any(c in path for c in ("\\", ":", "\x00"))
        )


class Research(Record):
    role: Literal[Role.RESEARCHER] = Role.RESEARCHER
    observations: tuple[Text, ...]
    questions: tuple[Text, ...]


class Criterion(Record):
    id: Text
    expected: Text


class Story(Record):
    role: Literal[Role.WRITER] = Role.WRITER
    outcome: Text
    criteria: tuple[Criterion, ...] = Field(min_length=1)
    exclusions: tuple[Text, ...]
    replaces: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = {c.id for c in self.criteria}
        if len(ids) != len(self.criteria) or ids.intersection(self.replaces):
            raise ValueError("Duplicate or retired criterion")
        return self


class Task(Record):
    owner: Literal[Role.DATABASE, Role.BACKEND, Role.FRONTEND, Role.VERIFIER]
    criteria: tuple[Text, ...] = Field(min_length=1)
    paths: tuple[Text, ...] = Field(min_length=1)
    check: Text
    instructions: Text
    depends_on: tuple[Role, ...] = ()


class Brief(Record):
    role: Literal[Role.MANAGER] = Role.MANAGER
    interface: Text
    tasks: tuple[Task, ...]
    risk: Text
    rollback: Text

    def check_scope(self, profile: ProjectProfile, story: Story) -> None:
        owners = {t.owner for t in self.tasks}
        if len(owners) != len(self.tasks):
            raise ValueError("Duplicate task owner")
        for t in self.tasks:
            if not set(t.depends_on) <= owners or len(set(t.depends_on)) != len(t.depends_on):
                raise ValueError("Invalid task dependencies")
            if t.owner != Role.VERIFIER and Role.VERIFIER in t.depends_on:
                raise ValueError("Verification follows implementation")
            if profile.database and t.owner == Role.BACKEND and Role.DATABASE not in t.depends_on:
                raise ValueError("Backend requires the database migration")
        TopologicalSorter({t.owner: t.depends_on for t in self.tasks}).prepare()
        ids = {c.id for c in story.criteria}
        if {cid for task in self.tasks for cid in task.criteria} != ids:
            raise ValueError("Tasks must cover exactly the current story criteria")
        for task in self.tasks:
            if task.check not in profile.checks or not all(
                profile.permits(task.owner, path) for path in task.paths
            ):
                raise ValueError("Task outside project profile")


class QueryPlan(Record):
    workload: Text
    comparison: Text
    index_columns: Literal["account,status", "status,account"]
    tradeoffs: Text
    rollback: Text


class Proposal(Record):
    """A complete replacement for one agreed file. The host computes the actual diff."""

    path: Text
    interface: Text
    summary: Text
    content: str = Field(min_length=1)


class Change(Record):
    role: Literal[Role.DATABASE, Role.BACKEND, Role.FRONTEND]
    paths: tuple[Text, ...]
    interface: Text
    summary: Text
    content: str | None = None
    candidate: str | None = None
    checks: tuple[Text, ...] = ()

    def check_scope(self, brief: Brief) -> None:
        allowed = {p for task in brief.tasks if task.owner == self.role for p in task.paths}
        if self.interface != brief.interface or not self.paths or set(self.paths) - allowed:
            raise ValueError("Change outside approved brief")


class Evidence(Record):
    criterion: Text
    test: Text
    observed: Text
    result: Literal["pass", "fail", "unverified"]


class CheckResult(Record):
    name: Text
    candidate: Text
    image: Text
    observation: Text
    exit_code: int


class Verification(Record):
    role: Literal[Role.VERIFIER] = Role.VERIFIER
    candidate: Text
    results: tuple[Evidence, ...]
    content: str | None = None
    checks: tuple[CheckResult, ...] = ()

    def check_coverage(self, story: Story, candidate: str) -> None:
        ids = [e.criterion for e in self.results]
        if self.candidate != candidate or sorted(ids) != sorted(c.id for c in story.criteria):
            raise ValueError("Evidence is stale, incomplete, or duplicated")


class Finding(Record):
    criterion: Text
    severity: Literal["blocking", "advisory"]
    owner: Role
    evidence: Text
    correction: Text


class AcceptanceTests(Record):
    path: Text
    content: str = Field(min_length=1)


class Review(Record):
    findings: tuple[Finding, ...]


class Validation(Record):
    role: Literal[Role.VALIDATOR] = Role.VALIDATOR
    candidate: Text
    findings: tuple[Finding, ...]


type Document = Annotated[
    Research | Story | Brief | Change | Verification | Validation, Field(discriminator="role")
]


class Handoff(Record):
    schema_version: Literal[1] = 1
    revision: PositiveInt
    inputs: tuple[PositiveInt, ...]
    document: Document


class Decision(Record):
    gate: Literal["story", "brief", "review", "budget", "question", "blocked"]
    revision: int = Field(ge=0)
    ticket: Text
    actor: Text
    at: datetime
    action: Literal["approve", "revise", "cancel", "extend", "answer", "retry"]
    comment: str = ""
    scope: Scope | None = None
    budget: PositiveInt | None = None
    candidate: str | None = None
