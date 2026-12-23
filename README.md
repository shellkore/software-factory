# Software Factory

Software Factory aims to turn a feature request into a reviewable change. Seven specialized agents share the work, with a human approving the requirements, the technical plan, and the final result.

The [first release stack](docs/implementation-plan.md#technology-stack) pairs **GPT-6.3 Astra** (`gpt-6.3-astra`) through the OpenAI Responses API with Python 3.14, LangGraph, Pydantic, and SQLite. The [implementation plan](docs/implementation-plan.md) covers agent communication, permissions, and delivery milestones.

## Run the offline walkthrough

Milestones 1 and 2 are available. Seven scripted agents take a CSV export request through three human decisions. All code changes and test results shown in the walkthrough are synthetic. It requires no API key, makes no model calls, and cannot edit a target repository or publish a pull request.

With [uv](https://docs.astral.sh/uv/) installed, run these commands from the repository root.

```sh
uv sync --locked
uv run --locked factory demo
```

The CLI prints the run ID and the available commands at each stop. Prefix the printed `factory` commands with `uv run --locked` when the virtual environment is inactive. Each decision ticket is specific to the pending revision.

1. **Story** — Approve all 300 matching rows or use `revise --scope page` to choose only the 20 visible rows. Revising retires the earlier criterion and returns to story approval.
2. **Brief** — Check the proposed API, affected paths, and checks. Approval runs the simulated engineers, verifier, and validator.
3. **Review** — Inspect the evidence and approve to finish locally. Use `cancel` at any stop to end the run and retain its history.

| To try | Command |
| --- | --- |
| Inspect the pending decision | `uv run --locked factory show RUN_ID` |
| Read the full review packet | `uv run --locked factory show RUN_ID --json` |
| Continue after interruption | `uv run --locked factory resume RUN_ID` |
| Exercise a blocked review | `uv run --locked factory demo --short-export` and approve the all-rows story and brief |
| Exercise the budget pause | `uv run --locked factory demo --budget 2` and approve the story |
| Run the automated checks | `uv run --locked pytest -q` and `uv run --locked ruff check src tests` |

Each simulated agent step consumes one budget unit. Revising a story can require extending the budget. Checkpoints, local usernames, and decision comments stay in `~/.software-factory/demo.sqlite3` by default. Set `FACTORY_DB` to use a different local file. Use one operator process per run at a time.

## Agent roles

| Agent | What it hands off |
| --- | --- |
| Researcher | A map of relevant code, existing behavior, and open questions |
| Story writer | A user story with testable acceptance criteria |
| Project manager | A technical brief covering scope, interfaces, and risks |
| Backend engineer | Service changes, unit tests, and an API contract |
| Frontend engineer | User-facing changes that follow the agreed contract |
| Test verifier | A pass, failure, or untested result for each acceptance criterion |
| Validator | An independent review that links each gap to the responsible agent |

## Human decisions

1. **Approve the story.** Does it describe the right outcome? Resolve ambiguity before planning.
2. **Approve the technical brief.** Check the proposed interfaces and scope before either engineer changes files.
3. **Review the evidence.** Send gaps back to the responsible agent and repeat the affected checks. Decide whether to open a pull request.

## Next milestone

Connect the three planning roles to GPT-6.3 Astra against an isolated sample app. See the [delivery sequence](docs/implementation-plan.md#delivery-sequence) for the scope and exit tests.

## Inspiration

The workflow draws on Ray Fu’s [YouTube Short](https://www.youtube.com/shorts/CVtd7Me_uP4) and [companion guide](https://www.raycfu.com/guides/software-factory-claude-agents).
