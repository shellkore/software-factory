# Software Factory

Software Factory aims to turn a feature request into a reviewable change. Seven specialized agents share the work, with a human approving the requirements, the technical plan, and the final result.

The [first release stack](docs/implementation-plan.md#technology-stack) pairs **GPT-6.3 Astra** (`gpt-6.3-astra`) through the OpenAI Responses API with Python 3.14, LangGraph, Pydantic, and SQLite. The [implementation plan](docs/implementation-plan.md) covers agent communication, permissions, and delivery milestones.

## Proposed workflow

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

## First design exercise

Walk through “Let users export filtered results as CSV” on paper. If the table shows 20 of 300 matches, which rows should the file contain? Follow that decision from the story through the API contract to the acceptance test. The exercise succeeds if a reviewer can trace the decision without reading the agents’ chat history.

## Inspiration

The workflow draws on Ray Fu’s [YouTube Short](https://www.youtube.com/shorts/CVtd7Me_uP4) and [companion guide](https://www.raycfu.com/guides/software-factory-claude-agents).
