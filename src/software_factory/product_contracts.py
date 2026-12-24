"""Repository-qualified handoffs for product planning and patch generation."""

from graphlib import TopologicalSorter

from pydantic import Field

from .baseline import Blocked
from .contracts import Record, Research, Role, Story, Text
from .repositories import Owner, Slug, Snapshot, check_paths


class NewRepository(Record):
    id: Slug
    purpose: Text
    owner: Owner
    rationale: Text


class Assignment(Record):
    id: Slug
    repository: Slug
    owner: Owner
    paths: tuple[Text, ...] = Field(min_length=1, max_length=100)
    criteria: tuple[Text, ...] = Field(min_length=1)
    instructions: Text
    check: Text
    depends_on: tuple[Slug, ...]


class ProductBrief(Record):
    interface: Text
    tasks: tuple[Assignment, ...] = Field(min_length=1, max_length=64)
    new_repositories: tuple[NewRepository, ...]
    risk: Text
    rollback: Text

    def validate_scope(
        self, repos: dict[str, Snapshot], reserved: tuple[str, ...], story: Story, build: bool
    ):
        proposals = {r.id: r for r in self.new_repositories}
        check_paths(proposals)
        if len(proposals) != len(self.new_repositories) or proposals.keys() & (
            set(reserved) | repos.keys()
        ):
            raise Blocked("A proposed repository duplicates an existing name")
        ids = {t.id for t in self.tasks}
        if len(ids) != len(self.tasks):
            raise Blocked("Each assignment needs a unique task ID")
        if {c.id for c in story.criteria} != {c for t in self.tasks for c in t.criteria}:
            raise Blocked("The brief must cover exactly the approved criteria")
        writes = {}
        for t in self.tasks:
            if not set(t.depends_on) <= ids or len(set(t.depends_on)) != len(t.depends_on):
                raise Blocked(f"Invalid dependencies for {t.id}")
            repo = repos.get(t.repository)
            if repo:
                if t.owner not in repo.repo.owners:
                    raise Blocked(f"{t.owner} is not assigned to {t.repository}")
                if build and not repo.commit:
                    raise Blocked(f"{t.repository} requires a local checkout for patches")
                if repo.repo.files and not set(t.paths) <= set(repo.repo.files):
                    raise Blocked(f"File outside the allowed scope of {t.repository}")
            elif t.repository not in proposals or proposals[t.repository].owner != t.owner:
                raise Blocked(f"Undeclared repository or owner for {t.id}")
            writes.setdefault(t.repository, []).extend(t.paths)
        if proposals.keys() - writes.keys():
            raise Blocked("Every new repository needs an assignment")
        for paths in writes.values():
            check_paths(paths)
        TopologicalSorter({t.id: t.depends_on for t in self.tasks}).prepare()


class Edit(Record):
    path: Text
    content: str


class Edits(Record):
    task: Slug
    repository: Slug
    summary: Text
    files: tuple[Edit, ...] = Field(min_length=1, max_length=100)

    def validate_scope(self, task: Assignment):
        if (
            self.repository != task.repository
            or self.task != task.id
            or sorted(e.path for e in self.files) != sorted(task.paths)
        ):
            raise Blocked(f"Changes must match the exact repository, task and files for {task.id}")


PRODUCT_OUTPUTS = {
    Role.RESEARCHER: Research,
    Role.WRITER: Story,
    Role.MANAGER: ProductBrief,
    Role.BACKEND: Edits,
    Role.FRONTEND: Edits,
}
