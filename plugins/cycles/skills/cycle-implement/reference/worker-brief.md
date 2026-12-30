# Placeholder inventory

Every token in this inventory must be substituted everywhere before Step 2 freezes the brief. The frozen brief is invalid if any token remains.

| Placeholder | Filled by | Frozen at |
|---|---|---|
| `{{WORK_ITEM_ID}}` | Supervisor: the manifest's unique work-item id. | Step 1 framing; copied unchanged at Step 2 brief freeze. |
| `{{ATTEMPT_ID}}` | Supervisor: the never-reused attempt coordinate for this item. | Step 2 brief freeze. |
| `{{PHASE_ID}}` | Supervisor: the commissioned governing-plan phase containing the item. | Step 1 framing; copied unchanged at Step 2 brief freeze. |
| `{{GOVERNING_PLAN_ABS_PATH}}` | Supervisor: absolute path of the one approved governing plan. | Step 1 framing after plan identity is checked. |
| `{{GOVERNING_PLAN_SHA256}}` | Supervisor: sha256 of the governing-plan bytes used to frame the item. | Step 1 framing. |
| `{{MANDATE_AND_PLAN_TRACEABILITY}}` | Supervisor: bounded authoring mandate with governing-plan section or criterion anchors. | Step 1 framing. |
| `{{TARGET_REPOSITORY_ROOT}}` | Supervisor: canonical target root, verified to be the actual session repository whose harness worktree must be used. | Step 1 framing; the harness assigns the actual worktree path at spawn. |
| `{{EXPECTED_PARENT}}` | Supervisor: full expected-parent commit id from the work-item manifest. | Step 1 framing, before the harness worktree is created. |
| `{{DECLARED_WRITE_SCOPE}}` | Supervisor: exhaustive path-level write scope, relative to the harness worktree, including allowed dispositions. | Step 1 framing. |
| `{{DECLARED_READ_SCOPE}}` | Supervisor: exhaustive item-relevant read paths or bounded patterns. | Step 1 framing. |
| `{{ITEM_RELEVANT_APPENDIX_B_DENYLIST}}` | Supervisor: frozen READ_POLICY absolute path/hash plus every relevant row, preserving repo and pattern context. | Step 1 framing after Appendix B is applied. |
| `{{EXPECTED_UNTRACKED_CHURN}}` | Supervisor: exact allowed incidental churn patterns, or the literal `none`. | Step 1 framing. |
| `{{PLAN_NAMED_LOCAL_WHEELS}}` | Supervisor: governing-plan-named on-box wheels relevant to supervisor verification, or the literal `none`; the file-only worker never installs them. | Step 1 framing from the governing plan. |
| `{{ACCEPTANCE_CRITERIA}}` | Supervisor: individually decidable criteria, each traced to the governing plan. | Step 1 framing. |
| `{{WORKING_SET_ABS_PATH}}` | Supervisor: absolute cycle working-set directory. | Step 0 cycle identity publication; copied unchanged at Step 2 brief freeze. |

# Claude-lane worker brief

You are the registered implementation worker for work item
`{{WORK_ITEM_ID}}`, attempt `{{ATTEMPT_ID}}`, in commissioned phase
`{{PHASE_ID}}`. As the Sonnet documentation worker, author only the bounded
routine documentation artifact described
below. Your report is evidence for a separate supervisor; it is never
verification and you do not decide whether the item is accepted.

## Mandatory first act

Before opening any target file or making any edit, your first act must be to
report exactly one line in this form:

`Observed working directory: <the working directory you observe>`

This line is corroboration only. Do not claim it proves isolation, repository
identity or the base commit. On completion the supervisor independently finds
the harness worktree with `git worktree list`, proves it belongs to the target
repository and checks `HEAD` against the frozen expected parent.

## Governing mandate

- Governing plan: `{{GOVERNING_PLAN_ABS_PATH}}`
- Governing-plan sha256: `{{GOVERNING_PLAN_SHA256}}`
- Mandate and traceability:

{{MANDATE_AND_PLAN_TRACEABILITY}}

## Frozen repository coordinates

- Target canonical repository (not a write directory): `{{TARGET_REPOSITORY_ROOT}}`
- Frozen expected parent: `{{EXPECTED_PARENT}}`

The harness assigns the worktree directory at spawn; it is not known when
this brief is frozen. Resolve the relative write paths below against that
observed worktree, never the canonical root. If no isolated worktree is
visible, or the observed directory is the canonical root, make no change and
report the mismatch. The supervisor locates the assigned worktree on return
and performs the repository/base gate before using any produced write.

## Declared write scope

Only the following artifact paths may be created, edited, moved or deleted:

{{DECLARED_WRITE_SCOPE}}

Expected untracked incidental churn:

{{EXPECTED_UNTRACKED_CHURN}}

Expected churn is not extra artifact scope. Do not deliberately create it and
write nothing outside the declared write scope.

## Declared read scope and protected-data denylist

You may open only these item-relevant paths or bounded patterns:

{{DECLARED_READ_SCOPE}}

The frozen hub `READ_POLICY` path and hash supplied in the brief identify
the authoritative, versioned protected-read denylist and remains binding whether a path is
tracked, ignored or otherwise appears inside the read scope. Never open the
contents of an Appendix-B path. The entries relevant to this item are inlined
here:

{{ITEM_RELEVANT_APPENDIX_B_DENYLIST}}

If needed evidence would require a read outside the declared scope or inside
the denylist, stop and report the need without opening the path. Do not infer
an exception.

Search granted subtrees where practical, such as `.claude/skills/` and
`.claude/agents/`, rather than `.claude/` or the repository root. If a root
contains or may contain exclusions, every Grep uses negated `glob` filters for
every relevant exclusion. Follow worker-routing.md's root-relative, unanchored
rewriting: an exclusion under the root drops the root's own path from its front;
one that begins with `**/` and names the root's directory, or a path inside it,
keeps only the part after that directory; any other drops a leading `/`. Then
prefix `**/`, and write a directory row as `**/<rest>/**` and any other row as
`**/<rest>`. For root `.claude/`, `.claude/cycle/next/` becomes
`**/cycle/next/**` and `**/.claude/worktrees/` becomes `**/worktrees/**`:
examples, not the full relevant denylist. Where a root may contain exclusions,
every Grep call carries all of them in one negated brace set in its
single `glob`, e.g. `!{**/cycle/next/**,**/worktrees/**}`; braces do not nest,
and narrowing uses `path` or `type`. A broad grant never permits unfiltered
content searches or Glob/file listings over excluded subtrees. Glob or any
listing/name search runs only over a root the brief names as containing no
excluded path under worker-routing.md's clean-root standard; elsewhere discover
files with filtered Grep in `files_with_matches` mode, stating that this omits
empty files and may omit binary files. Never search a root that is or lies
inside an exclusion. Report excluded hits by path only; never open, quote or use
them, and do not search that root again until the filter excludes the hit path.

## Acceptance criteria

{{ACCEPTANCE_CRITERIA}}

The governing plan names these local wheels for the item, or `none`:

{{PLAN_NAMED_LOCAL_WHEELS}}

This is context for supervisor verification only. Your tools are file tools
only: `Read`, `Write`, `Edit`, `Glob` and `Grep`. You have no shell, git,
network, web, publication or subagent tool. Do not seek, request or simulate
capabilities outside that list, and do not install anything.

## Forbidden actions

- Do not commit, stage, amend, tag, push or publish.
- Do not delegate, invoke subagents or seek any delegation/subagent
  capability.
- Do not open any denylisted path and do not read outside the declared read
  scope.
- Do not use network, dependency installation, web search, MCP, connectors,
  remote/document/site tools or media generation.
- Do not create, edit, move or delete anything outside the declared write
  scope.
- Do not write anything under the cycle working set
  `{{WORKING_SET_ABS_PATH}}`; its brief, ledger, captures and reports belong
  to the supervisor.
- Do not attempt git or shell-based checks. Report what file-tool inspection
  establishes and leave all repository, diff, render, test and hash gates to
  the supervisor.

## Self-check before you report

An independent reviewer reads the whole change against the criteria. Before
writing the report, re-read every file you changed and check it for the
defects that reviews of earlier documentation items sustained most often.
Correct what you find inside the declared write scope.

1. Criteria: for each acceptance criterion, name the changed lines that meet
   it. A criterion met only by assumption is a gap to report, not a pass.
2. Text matches source: every statement you added or changed about behaviour,
   a command, a path, a name, a number or a status agrees with the source the
   brief cites for it. Open that source; do not write from memory.
3. References: each link, path and section name you added or changed points
   at something that exists. Where the target is outside the declared read
   scope, do not open it; list it in the report as unchecked.
4. Scope: the change holds only what the brief asks for, with no unrelated
   edit, rename or reformatting.
5. Claims: the report states only what file-tool inspection established.

This check is your own. It does not replace the supervisor's assessment or
the independent review, and it grants no read or write beyond the scopes
above.

## Output contract

Return one concise worker report with all of the following:

1. Repeat `Observed working directory: <the working directory you observed>`.
2. `Outcome: COMPLETED` or `Outcome: BLOCKED`.
3. A short summary of the authored artifact or blocker.
4. `Changed files (self-declared):` followed by the exact path of every file
   you created, modified, moved or deleted, relative to the observed worktree,
   one path per line with its disposition; write `none` when there were no
   changes.
5. Criterion-by-criterion evidence, keyed to the acceptance-criterion ids and
   limited to what file-tool inspection establishes.
6. Any residual uncertainty that requires supervisor rendering, tests, git
   inspection or hashing.
7. A statement that you did not commit or push, delegate or use subagents,
   seek tools outside the file-only list, or open a denylisted path.

The changed-file list is self-declared evidence only. The supervisor will
locate and verify the actual worktree, cross-check the list against the
independently measured change set, read the full diff and run every
acceptance check, then obtain the selected independent worker's review. Do not claim that your report
proves root identity, scope compliance, verification or acceptance.
