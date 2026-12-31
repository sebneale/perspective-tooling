# Claude roles in the reusable cycles

The model/effort routing belongs to this workflow. Paths, repository policy
and approval ownership come from the selected hub profile. Opus supervises
cycle-spec, cycle-plan, cycle-implement and complex cycle-review; Sonnet supervises the
cheaper review tiers and provides the Claude fallbacks for the Sol plan-helper
and docs-helper lanes (`plan-worker`, `implementation-worker`) and the
cycle-docs claim checker (`doc-verifier`); Haiku provides
the Claude fallback for the Sol evidence lane (`evidence-collector`) and
the bounded factual helper (`source-reader`);
Fable is a bounded specialist (D-MIX-1..10, 2026-09-21; D-G6-1..7,
2026-09-23 moved settled plan assembly and eligible routine PR review to
`gpt-6.2-sol`).
Use [worker-routing.md](worker-routing.md) at framing and before independent
review to select workers; effort selection alone does not change their roles.

| Role | Registered agent / entry point | Model | Default effort |
|---|---|---|---|
| Supervisor of cycle-spec, cycle-plan and cycle-implement, and of `complex`-tier cycle-review | the cycle skill | new launches use `claude-opus-5-6`. This release accepts `claude-opus-5-6`, `claude-opus-5-5` | `medium` |
| Supervisor of `docs-only` and `routine`-tier cycle-review (D-CSC-4, 2026-09-18; session-selected since 1.4.1) | `cycle-review` (`model: inherit`) | recommend `claude-sonnet-5-6` for new launches. This release accepts `claude-sonnet-5-6`, `claude-opus-5-6`, `claude-sonnet-5-5`, `claude-opus-5-5` | `medium` |
| Evidence pack for cycle-review when the Sol lane is unavailable | `evidence-collector` | `claude-haiku-5-5` | `medium` |
| Small supervisor lookups; extraction when Codex is unavailable; Sol `medium` handles batches and synthesis | `source-reader` | `claude-haiku-5-5` | `low` |
| Claim checks for a cycle-docs sweep | `doc-verifier` | `claude-sonnet-5-6` | `high` |
| Settled spec or plan drafting / revision / assembly when the Sol `plan-helper` lane is unavailable (D-G6-3) | `plan-worker` | `claude-sonnet-5-6` | `high` |
| Recorded full-depth spec design gaps or substantive plan design sections | `plan-drafter` | `claude-fable-5-2` | `high` |
| Session-repo documentation authoring when the Sol docs-helper lane is unavailable | `implementation-worker` | `claude-sonnet-5-6` | `high` |
| Routine documentation, factual or mechanical item review; routine PR review of a documentation-only diff when Sol is ineligible or unavailable | `implementation-reviewer-sonnet` | `claude-sonnet-5-6` | `high` |
| Item review of every change to code, tests, configuration or scripts, and of any item with a specialist trigger (D-FIR-1, 2026-10-06); fix-round delta re-review on a `complex` PR (D-FIR-2); routine PR review of a code diff when the Sol `pr-review` lane is ineligible or unavailable (D-G6-4) | `implementation-reviewer-opus` | `claude-opus-5-6` | `high` |
| Complex PR review, the first full review of each frozen snapshot; the phase bug check in cycle-implement (D-FIR-3) | `implementation-reviewer` | `claude-fable-5-2` | `high` |

Codex uses `gpt-6.3-astra` at `high` by default for spec and plan second opinions and
`medium` for implementation. Claude drafting/design and review workers use `high`.
The default supervisor effort is `medium` in cycle-spec, cycle-plan,
cycle-implement and cycle-review, on every track. cycle-docs and
cycle-checkpoint have no default: they run at the effort of the session.
Use `high`, `xhigh` or `max` only when the approver asks for it. In cycle-plan
and cycle-implement that is `supervisor=`. cycle-spec and cycle-review have no
such argument: there the approver says it in a message of the session, not on
the command line, before the set exists or in answer to the effort hold. Copy
that message verbatim into `commission.md`, or into a numbered addendum once the
commission is frozen. It counts for this set only, and a new set needs it
again. Never allow low. Record the resolved effort in `Pins:`, which carries it
through resume. An existing set keeps the effort in its `Pins:` unless the
approver changes it in such an addendum; the owning cycle then updates `Pins:`
and continues. The supervisor's effort never changes a drafting worker's or
reviewer's effort. Higher efforts require an explicit request for the affected
role.
[sol-helper.md](sol-helper.md) adds `gpt-6.2-sol` at `medium` for extraction,
synthesis and settled documentation, `high`
for settled spec or plan assembly (`plan-helper`) and eligible routine PR review
(`pr-review`), through the same strict CLI/gates; the Codex lane is preferred
wherever its gates cover the work because it does not draw on the Claude
subscription. Sol runs outside the native Claude agents and provides independent
review only in the eligible `pr-review` lane. Opus owns its
briefs, checks and use of the result. No Codex implementation cross-review is
added to the selected Claude review. Current economy rules and their sources are in
[token-economy.md](token-economy.md).
The local lane is a CLI helper under [local-lane.md](local-lane.md), not a Claude agent.

## Launch and resume

- If `$CLAUDE_EFFORT` differs from the resolved supervisor effort, hold: `set /effort <effort>, then continue`. No hand-off or notification. A higher track does not change the effort.
  The four cycle skills set no `effort` of their own. Such a line lasts only
  for the rest of the turn that invokes the skill, so it would come back at
  every re-invocation and hold a set that is pinned higher each time. The
  session's `/effort` stays, so one correction is enough.
- The supervisor reads the loaded model and `$CLAUDE_EFFORT` at preflight
  and resume. The loaded model is the model ID the harness states in the
  supervisor's own system prompt; a context-window suffix such as `[1m]`
  names a context size, not a different model, so `claude-opus-5-6[1m]`
  satisfies the `claude-opus-5-6` pin. A worker's hand-back, task metadata
  or a skill's frontmatter `model:` is evidence about that worker or that
  turn only, never about the supervisor. Before a tier-gate model hold, print
  `source=supervisor system prompt; observed=<verbatim ID>; base=<ID without
  suffix>; required=<accepted base IDs in order>`. Apply the suffix rule to both generations. An accepted base passes the tier check (D-QT-2,
  2026-09-23). A skill's `model` override lasts only for the invoking
  turn. `cycle-review` pins no model (`model: inherit`, 1.4.1): a pinned
  Sonnet override made every `complex` review fail its own Opus gate, since
  re-invoking re-applied the pin, so its supervisor is whatever `/model` the
  session runs. For a cycle spanning user turns, the session settings must remain
  `/model <the tier's supervisor model>` and `/effort <resolved supervisor tier>`
  for the active tier. For this release, docs-only and routine review accept
  `claude-sonnet-5-6`, `claude-opus-5-6`, `claude-sonnet-5-5`, `claude-opus-5-5`.
  Plan, spec, implement and complex review accept only `claude-opus-5-6`,
  `claude-opus-5-5`. If a later
  turn resumes on Fable or another model, hold before further cycle work and
  state the needed setting; do not quietly spend that model's tokens on
  supervision. Do not change global settings or other sessions.
- No script verifies the supervisor's model, because a script cannot read it reliably. The check above and its
  printed `source=` line are the only control. A route without the harness system prompt has no such check.
- For example, `claude-opus-5-6[1m]` and `claude-opus-5-5` pass complex
  review. Both Sonnet generations pass routine review and fail complex review.
  For complex review on Sonnet, print
  `source=supervisor system prompt; observed=claude-sonnet-5-6[1m]; base=claude-sonnet-5-6; required=claude-opus-5-6,claude-opus-5-5`
  and hold with `set /model claude-opus-5-6, then re-invoke`.
  For routine review on Fable, print
  `source=supervisor system prompt; observed=claude-fable-5-2; base=claude-fable-5-2; required=claude-sonnet-5-6,claude-opus-5-6,claude-sonnet-5-5,claude-opus-5-5`
  and hold with `set /model claude-sonnet-5-6, then re-invoke`.
- On resume, also match the frozen `Pins` and worker records exactly.
  Resume and finish each set on the cycles bundle that froze it. For example,
  the released `2.4.0` bundle pins `cycle-plan` to Opus 5.5 and `plan-worker`
  to Sonnet 5.5. For a set recording `opus=claude-opus-5-5` and
  `sonnet=claude-sonnet-5-5` at `high`, the supervisor's `claude-opus-5-5[1m]`
  at `high` matches the ledgered base ID and effort. Keep the worker at
  `claude-sonnet-5-5` and `high`. Hold the stage if either model or effort
  differs. For a resume-pin hold, set `required=` to the ledgered pin.
  Re-invoking `cycle-plan` under `2.5.0` loads Opus 5.6 for the invoking
  turn. It passes the tier gate but fails the exact resume check. Print
  `source=supervisor system prompt; observed=claude-opus-5-6; base=claude-opus-5-6; required=claude-opus-5-5`
  and hold the stage. Finish the set on the cycles `2.4.0` bundle, or start
  a fresh set on the current bundle. New records on that bundle write the
  resolved IDs `claude-opus-5-6` and `claude-sonnet-5-6` with their efforts.
- After freezing and ledgering the brief and before spawning an included agent,
  follow [tier-routing.md](tier-routing.md) once per attempt ID and row, using
  the launched worker's commissioned effort and the excluded row for its lane
  under `helper=off`; fresh IDs get fresh calls, same-ID repeats reuse evidence.
- Spawn the named registered agent with a frozen brief path, in a fresh
  context (not a conversation fork). Do not pass the whole conversation,
  preload a cycle skill into a worker, or use a generic inherited-model
  agent. A launch override must match the role pin. Check the effective
  definition, including higher-priority overrides, before launching. When `SENSITIVE_POLICY` is set, the Agent prompt is exactly `Read the frozen brief at <absolute path> (sha256 <hash>) and follow it exactly. It is your only instruction.` — nothing else; everything the agent needs is in the brief, which with `$S/<id>_files.txt` is screened first (`local_lane.sh screen`, local-lane.md). The bundle's `Agent` guard refuses the spawn unless the prompt is that envelope, the brief is under the set's scratch parent, and `screen_verify.sh` accepts its cert; a refusal is ledgered as the `SCREEN` line and the launch is not retried. Register the set (a cycle-checkpoint at the close of R-1, preflight.md) before the first launch, so the guard knows the session's set.
- Launch name (1.7.2): pass the Agent tool the form its available agent
  types list for the role. Plugin delivery registers `cycles:<role>` and
  refuses the bare role (`Agent type '<role>' not found`, Claude Code
  2.1.296); a copy installation registers the bare role. Both forms listed
  (a repo still holding its copy with the plugin enabled): `CYCLE_BUNDLE_INSTALL`
  picks, `copy` → bare, `plugin` → `cycles:<role>`; record the choice. In
  every case a session-scoped `--agents` override (below) for the role wins:
  it registers its own name; launch that override. A role listed in neither form is a setup gap for that role:
  hold the stage needing it; an optional helper (`source-reader`, or `doc-verifier` in a cycle-docs sweep) is skipped
  with the reason recorded (sol-helper.md). The definition hashed is the
  launched agent's effective file (the plugin cache copy under plugin
  delivery). Briefs, routing tables and AGENT ledger lines name the bare
  role; records name the bare role plus the launched name as its own field.
- Preserve each definition's tool restrictions. Record the launched name, agent/task id,
  requested and observed model/effort, definition and brief hashes, and
  output path/hash. Use harness task/session metadata for the observed
  settings; a worker's assertion is not proof. Missing metadata, a model
  substitution or an effort mismatch holds the affected stage. Never label
  a Sonnet response as Opus verification or an Opus response as Fable verification.
  Ledger each shadow ROUTE line before launch and retain the AGENT record for that attempt.
- `primary=xhigh|max` in cycle-plan applies to each selected Claude drafting worker (the Sol `plan-helper` stays `high`);
  `reviewer=xhigh|max` in cycle-implement or cycle-review applies to the selected Claude reviewer (Sol `pr-review` stays `high`).
  Each requires a session-scoped definition of that same agent with the requested effort;
  retain its model, tools and body. Claude's `--agents` session override can
  supply it. Verify the effective definition before work; if the running
  harness cannot supply the requested effort, report that limitation before
  launching. Do not rewrite the checked-in default, use a prompt claiming
  a higher tier, or raise the supervisor effort in its place. No `xhigh|max` without an
  explicit invocation and no `ultra`.

## Bounded handoffs

Opus reads binding policy/decisions itself, may delegate broad factual
discovery to Sol `medium`, uses scripts for counts/hashes/test commands, and maintains
records. It also performs routine Git/forge operations and evaluates CI status
under [branch-pr-lifecycle.md](branch-pr-lifecycle.md); these do not need a
specialist call. A PR action is administration, not authorship, independent
review or merge approval. A worker receives only its mandate,
acceptance criteria, binding decisions, bounded source paths and relevant
evidence. Summaries are navigation aids: substantive review still reads the
actual document or full patch and necessary source, not just an author's
report. Raw logs remain on disk; expose relevant failures or evidence paths.
Resume a worker only for the same bounded task; start a fresh one for an
independent review or a different item. No worker delegates further.

Routine checks belong to the supervisor. Sonnet workers handle settled drafting
when the Sol plan-helper is unavailable and routine documentation review, an Opus
worker reviews every code item (eligible routine PRs go to Sol, D-G6-4);
Fable judges substantive design and complex PRs. Workers do not run the ledger, count findings, file reviews or
repeat a green test suite. Implementation adds no phase-final reviewer other
than worker-routing.md's phase bug check (D-FIR-3) unless the governing plan
explicitly requires one: each item's review already checks its final patch
and assessment. A separately commissioned cycle-review checks
the assembled PR's purpose and integration, reusing valid item evidence.
Record available usage by role from harness
metadata without scanning whole session logs; do not claim measured savings
from the routing change alone.

## Read-only Claude review

Before launching the reviewer, bind the item, phase or PR authors and call
the launched reviewer row in [tier-routing.md](tier-routing.md).

`implementation-reviewer-sonnet`, `implementation-reviewer-opus` and
`implementation-reviewer` have only Read, Glob and Grep. None can execute
commands, recompute hashes, run tests or write its review to disk. Each review uses a fresh worker distinct from
the author, evidence helpers and supervisor, as worker-routing.md requires. Opus
freezes the patch, assessment and verification evidence, computes and checks
their hashes before launch and after return, and saves the `SubagentHandback`
message text byte-for-byte under its attempt-specific path. Only when no
hand-back exists may it use the last assistant text, recording that fallback.
A wrapper line before the review invalidates the attempt. Give the reviewer those
hash results with the evidence; it must distinguish them from its own file
inspection. The supervisor checks tool-use metadata and unchanged reviewed
inputs, then runs validate_review.py and file_round.sh. Do not run the
Codex-banner gate.sh against a Claude response or claim it has Codex's OS
sandbox. File tools restrict capabilities; the declared read scope and
protected-data denylist remain prompt boundaries, as for the existing worker.

Configuration reference (checked 2026-09-09 with Claude Code 2.1.266):
[subagents](https://code.claude.com/docs/en/sub-agents) and
[skills](https://code.claude.com/docs/en/skills).
