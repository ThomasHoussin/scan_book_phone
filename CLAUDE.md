@AGENTS.md

## Claude Code Workflow

This section applies to Claude Code only. `AGENTS.md` holds the rules shared with other coding agents.

### Roles

The main session plans, splits the work, briefs the agents and integrates. The agents live in `.claude/agents/`; each one sets its own model and effort in its frontmatter.

| Step | Agent |
|------|-------|
| Implementation of a work package | `implementer` |
| Tests | `test-creator` |
| Code review | `code-reviewer` |
| Security review (sensitive areas) | `security-vuln-reviewer` |
| Lint | `lint-fixer` |

### Delegating Implementation

- Delegate a work package to `implementer` when it spans several files or is well bounded. Make a change of a few lines directly: the brief and the handoff would cost more than the change
- Launch `implementer` with `model: opus` for a hard package: uncertain root cause, cross-cutting change, or a second attempt after a failed one
- A brief states the goal, the files the agent owns, the constraints and non-goals, the done criterion and the summary to return. The agent knows nothing else
- Agents running in parallel never share a write scope
- Integrate from the agent's summary and the test results. Do not re-read the whole diff: that is the job of `code-reviewer`

### Quality Gates

After implementation, run the pipeline of `AGENTS.md` in this order: `test-creator`, `code-reviewer`, `security-vuln-reviewer` when the change touches a sensitive area, `lint-fixer`.

Send review findings back to `implementer` unless the fix is trivial, then review again what changed.
