## Write surface and boundaries

1. Each item's frozen declared write paths, derived from the plan's anchors.
2. The execution record, appended per item, committed at phase close and at
   any terminal stop. The sole exception to append-only is replacing its
   Plain-English summary block at these phase/terminal record commits
   ([autonomy.md](../../cycle-plan/reference/autonomy.md#5-plain-english-summaries)); everything below remains append-only.
3. The governing plan's `Status:` suffix, append-only `## Execution` entry and
   branch/delivery metadata (including recorded adoption for a legacy plan). A [clause-changing item or numbered addendum commit](../../cycle-spec/reference/spec-use.md) may update only the plan’s `Spec:` digest and the S-IDs of clauses it adds or retires wherever the plan names them, including every phase and `Deferred:` lines. Run both checker forms on the item patch or addendum commit, subject to the same limits for an unreadable narrative outside the repository and a `Spec: none` header.
4. `$S`, `$CYCLE_SCRATCH_ROOT/run-state/` (created by `explicit_run.sh check`), the fixed probes
   `$CYCLE_SCRATCH_ROOT/implementation-cycle/writeprobe{,2}/` (rebuilt by
   `reset_probes.sh "$CYCLE_SCRATCH_ROOT"` after ownership checks), and the fixed worktree roots.
5. Local commits: one per accepted item in the owning repository (worktree
   commit + cherry-pick to its recorded cycle branch), one record commit per phase close or terminal stop;
   always `git commit --only -- <exact paths>`, never bare, `-a` or globs.
6. Required close-out documentation and tracker reconciliation under
   [closeout.md](closeout.md), using the hub's canonical
   destinations and frozen bookkeeping paths. A release only when a
   commissioned phase names it, using that hub's release procedure.
7. The selected root's `.claude/cycle/next/<C>.md` and a fulfilled input hand-off's closed stub, in the existing terminal/record commit under cycle-checkpoint's exact-path publication rules.
8. Cycle-branch refs for newly commissioned repos, exact branch pushes and
   PR create/update under recorded authority, plus exact-path stable PR
   receipts under branch-pr-lifecycle.md. No implied merge or CD authority.

Named side effects: router files in `$CYCLE_SCRATCH_ROOT/run-state/`, the failure log in its folder `cycle-log/`, the persisted Codex session under `~/.codex/`, declared
untracked churn (venvs, `__pycache__`, `dist`/`build`, egg-info, tool caches,
coverage), `.git/worktrees` administration, harness worker worktrees. A fixed
worktree is created detached at the expected parent; before reuse it is
taken for this set, proven to be this skill's (ledgered path and HEAD), removed,
pruned and recreated.

### Fixed worktree holder

`$CYCLE_SCRATCH_ROOT/<kind>-cycle/wt/<repo-id>` is one folder for every set of that
kind on the repository. `checkpoint.sh worktree "$S" take <path>` names the claimed set
as its holder in `wt/.<repo-id>.holder` and ledgers the take. It changes nothing in the
folder. Run it before every `git worktree add` or `remove` there, in each item, fix round and
session: for the holder a repeat only prints `held`, and a set that was released may have lost
the folder. A set that used the folder under 2.7.0 takes it too: a clean folder with a
`--reason` that names its ledgered creation, a changed one with the approver's ruling.
The launcher refuses a workspace-write run in a folder whose holder record does not name this
set, also when the record is empty, linked or damaged (`refused/wrapper cmd=launch why=holder`).

| Line | Meaning and next step |
|---|---|
| `WORKTREE ok <repo-id> why=<why> from=<set>` | This set holds the folder: `free` (no folder), `left` (clean, its set was cleared), `reason` or `addendum` |
| `WORKTREE held <repo-id>` | It already did |
| `WORKTREE given <repo-id>` | The folder has no holder any more |
| `WORKTREE busy <repo-id>` (exit 5) | Another `take` or `give` is at work. Repeat the command |
| `take`: `why=live` | Another set that holds it is claimed. Wait until it is cleared or gives the folder up. No option waives this |
| `take`: `why=runs` | A run of that set has not ended, or its state could not be read. Settle it in that set. No option waives this |
| `take`: `why=unfinished` | The folder exists and its set was released, not cleared. Resume that set, or ask the approver |
| `take`: `why=dirty` | The folder holds uncommitted changes. Ask the approver |
| `take`: `why=unrecorded` | A clean folder without a holder, or with one whose set directory is gone. Search the ledgers of this kind's sets for its creation. If they name it, and each set that created it is cleared or is this one, repeat with `--reason <text>`. Otherwise, also when no ledger names it, ask the approver |
| `take`: `why=not-a-worktree` | Stop for the approver |
| `give`: `why=holder` | This set does not hold the folder. With `holder=-` there is nothing to give: go on. Otherwise leave the folder alone |
| `give`: `why=present` | Remove the worktree first |
| `CLAIM refused …`, `CLAIM busy …` | This session does not hold the set: claim it first. Or another command holds its lock: repeat |
| Other `FAIL worktree …` lines | `requires a claimed set`: claim it first. `root must be canonical`: `wt` is a link, stop for the approver. Any other: an argument is wrong, correct it |
| `FAIL worktree holder record …` | The record is damaged, or names a set under another scratch root, for example after a move. Show it to the approver. On their word delete `wt/.<repo-id>.holder`: the folder then has no holder |

With the approver's ruling, repeat with `--addendum <file>`, a file `addendum*` in this set
that names the folder and what may be lost. When the set needs the folder no more, at the
latest before its final release or clear, freeze what must be kept, remove the worktree and run
`checkpoint.sh worktree "$S" give <path>`. A set that is only released keeps the folder.

**Protected surfaces.** The profile's `WRITE_POLICY` is the approved write
classification; `PROTECTED_ROOTS` is its explicit operational extract,
consumed with `CYCLE_REPO_MAP` by `checkpoint.sh capture "$S" --protected`. At cycle open, hash
every repository's `.gitignore`, `.git/info/exclude` and any global exclude
and compare with the appendix inventory; a new rule not in the expected-churn
whitelist is **protected by default** and is noted in the record — it stops
the cycle only if an item's write scope touches it (then the approver approves an
appendix amendment). No per-boundary re-hashing.

**Read boundary.** The profile's `READ_POLICY` governs tracked and ignored
data alike. Every prompt and brief inlines the item-relevant rows and
the declared read scope; API-backed agents never open denylisted bytes;
data-dependent verification runs locally under the supervisor and exposes
approved aggregates only. A prompt mandate plus report check, not a
mechanical guarantee — recorded as such.

**Never infer authority** for push, remote publication, deployment,
retention or backup operations, live service or container actions, GPU/vLLM
contact or inference: each needs the applicable explicit plan gate and
in-session decision. Follow the profile's host, data-residency and cross-hub
rules. File discovered defects and proposed work at its canonical destinations
under closeout.md; routine bookkeeping does not commission their execution.

A profile's `wake=on` (binding `CYCLE_LOCALAI_WAKE=on`) is the approver's recorded decision for the local lane's preflight wake only (local-lane.md); no other power or live action follows from it, and an agent never sets it.
