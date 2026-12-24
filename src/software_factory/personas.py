"""Project-scoped Codex personas shared by source checkouts and built wheels."""

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Literal

from .baseline import Blocked
from .contracts import MODEL, Record, Role, Text

PACKAGE = Path(__file__).resolve().parent
AGENTS = (
    PACKAGE.parents[1] / ".codex" / "agents"
    if PACKAGE.parent.name == "src"
    else PACKAGE / "personas"
)


def agent_name(role: Role) -> str:
    # Keep existing checkpoint and task owner IDs stable.
    return (
        f"{role.value}-engineer"
        if role in (Role.DATABASE, Role.BACKEND, Role.FRONTEND)
        else role.value
    )


class Persona(Record):
    name: Text
    description: Text
    developer_instructions: Text
    product_instructions: Text | None = None
    model: Text
    model_reasoning_effort: Literal["low", "medium", "high", "xhigh"]

    @property
    def revision(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def register(self, folder: Path, reference: str, product=False) -> list[str]:
        """Register only the chosen role for this temporary Codex parent."""
        layer = folder / f"{self.name}.toml"
        if product and not self.product_instructions:
            raise Blocked("Missing product instructions for this agent")
        instructions = (
            (self.product_instructions if product else self.developer_instructions)
            + f'\nFor this assignment include the public task reference "{reference}" '
            'in the top-level "task_reference" field of your JSON response.'
        )
        settings = {
            "model": self.model,
            "model_reasoning_effort": self.model_reasoning_effort,
            "developer_instructions": instructions,
        }
        layer.write_text(
            "\n".join(
                f"{key} = {json.dumps(value, ensure_ascii=False)}"
                for key, value in settings.items()
            ),
            encoding="utf-8",
        )
        prefix = f"agents.{self.name}"
        return [
            "-c",
            f"{prefix}.config_file={json.dumps(str(layer), ensure_ascii=False)}",
            "-c",
            f"{prefix}.description={json.dumps(self.description, ensure_ascii=False)}",
            "-c",
            "agents.max_concurrent_threads_per_session=1",
        ]


def load_persona(role: Role) -> Persona:
    expected = agent_name(role)
    path = AGENTS / f"{expected}.toml"
    try:
        if path.is_symlink() or path.stat().st_size > 32768:
            raise Blocked(f"Unexpected persona file: {path.name}")
        persona = Persona.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise Blocked(f"Missing or invalid Codex persona: {path.name}") from error
    if persona.name != expected or persona.model != MODEL:
        raise Blocked(f"Expected {expected} with {MODEL} in {path.name}")
    return persona
