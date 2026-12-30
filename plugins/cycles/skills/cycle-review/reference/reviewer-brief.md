# PR review brief

The supervisor fills all placeholders by quoted substitution in a frozen copy
[routine+complex]; follow tier-procedures.md for opener-count and path checks
before launch. Edits after freeze restart the round. Read the supplied
scope only; the listed protected-data exclusions bind even to tracked files.
In every round, point every search or listing tool (Grep, Glob, `rg`, `find`,
`ls`) only at the snapshot directory named below, a path below it, a single
regular file this brief names by absolute path, or the read-only worktree
named in this brief under its search rule below; never point one at the set
root or any other parent of the snapshot directory, which holds out-of-scope
working files. Inside the worktree, list or search without filters (Glob,
`find`, `ls`, unfiltered Grep or `rg`) only below a clean root the brief
names with its recorded checks; elsewhere in the worktree use only Grep or
`rg` with the brief's negated filter, rewritten for each search root under
the normalization that the brief states in its worktree search rule; never search a
root that is or lies inside an exclusion, and after a hit inside an excluded
path run no further search of that root until the filter excludes it; no
listing tool. Neither grant widens the read scope; a brief with no worktree
permits no working-tree source search.
Use the selected registered reviewer's file-only tools. No commands, network,
edits, delegation, acceptance decision, native approval or merge.
Codex clause (Sol `pr-review`, sol-helper.md): you run in a read-only
sandbox; `git show`, `git diff` and `git log` are allowed only at the frozen
SHAs and only limited by `-- <path>` to allowed read paths outside every
exclusion. To read a file at the frozen head, use `git show <head SHA>:<path>`
under the same path limits. A directory or repository-root pathspec must also carry every Git
exclusion pathspec the brief lists with the allowed read paths, copied exactly;
never derive one from an exclusion row yourself, and if the brief lists none
(not even `none`), run no directory or repository-root Git command.
Limit `git log` history walks to the frozen `<base>..<head>` range.
Pickaxe or other history content search (`-S`, `-G`) and any
patch output over paths not limited that way are forbidden. You may use
`sed -n` on any allowed absolute read path (a path relative to the repository
is the working tree, not the frozen head), and `grep` or any listing only on a root
the search rule above permits (no `git grep`, `git ls-files` or other
working-tree search); nothing that writes, installs, runs tests or reaches
the network; return the review as your final response.

- PR identity and purpose: {{PR_IDENTITY_AND_PURPOSE}}
- Role/model/effort, routing reason and specialist triggers: {{REVIEWER_ROUTE}}
- Frozen head, target and merge-base SHAs: {{GIT_COORDINATES}}
- Prospective combined tree/source and integration evidence, if needed: {{INTEGRATION_PATHS_AND_HASHES_OR_NOT_APPLICABLE}}
- Commission, plan and binding decisions: {{MANDATE_PATHS_AND_HASHES}}
- Allowed read paths and protected exclusions: {{READ_SCOPE_AND_DENYLIST}}
- Snapshot directory (search root; absolute `$Q`): {{SNAPSHOT_DIR}}
- Worktree search rule (clean roots with their recorded checks and the negated filter for every other worktree search; `none` without an inspection worktree): {{WORKTREE_SEARCH_RULE}}
- Supervisor input-hash checks: {{HASH_CHECK_EVIDENCE}}

Review these objects in order:

1. `CHANGE-SET`: {{FULL_PATCH_PATH_AND_HASH}}, the PR diff and commit
   inventory (complete, or filtered where the read scope lists withheld paths); source is at {{READ_ONLY_WORKTREE_AND_HEAD}}.
2. `ASSESSMENT`: {{ASSESSMENT_PATH_AND_HASH}}, including the acceptance/evidence
   map, local checks, native approvals, CI and linked-PR dependencies.

Prior reviews, adjudications and explicit evidence-reuse mappings:
{{PRIOR_EVIDENCE_PATHS_AND_HASHES_OR_NONE}}

Inspect the whole resulting change, including interactions and changes after
item review. Test every acceptance claim against actual source and evidence.
Do not repeat an unchanged item's review mechanically, but do not assume
coverage from a green summary. Check unrelated ancestry/scope, missing purpose,
regressions, docs/trackers, dependencies and final-head/base integration.
Distinguish supplied test/hash results from your own file inspection. Missing
evidence is a finding; no false claims of running commands. When prior findings
exist, address unresolved ones in the assessment verdict with concrete evidence.

Return only the raw review for round {{ROUND_NUMBER}}. In round 1 start with the object lines.
Review the whole refreshed snapshot at the next round number. With no open IDs start with the object lines (the supervisor validates with `--prior none`). From round 2 with open IDs start with CLOSURE TABLE, then `| Finding ID | Verdict | Evidence |`, `|---|---|---|` and one row `| <ID> | <PRESENT-AND-SOUND|NOT-LANDED|REGRESSED> | <evidence> |` per ID in {{PRIOR_SUSTAINED_IDS}}. Use the exact `prior_open` list from the previous round's latest roundstat JSON, including supervisor-closed IDs awaiting reviewer closure. Follow with the object lines.
Use `CHANGE-SET/<part>[/<sub>]` or `ASSESSMENT/<part>[/<sub>]`: the part is the first path component (first two under packages/ or plugins/, escaping component bytes outside A-Z a-z 0-9 . _ @ + - as uppercase %XX), or assessment for an assessment finding.

```text
CHANGE-SET — CONCUR|CONCUR-WITH-CHANGES|OBJECT — <reason>
ASSESSMENT — CONCUR|CONCUR-WITH-CHANGES|OBJECT — <reason>

F{{ROUND_NUMBER}}.<k> — BLOCKER|MAJOR|MINOR — <object>/<part>[/<sub>]
Claim: <specific falsifiable defect>
Evidence: <allowed local path:line or direct supplied evidence>
Recommended change: <what the owner should correct>

Overall verdict: CONCUR|CHANGES-REQUIRED|OBJECT
```

The supervisor declares any non-literal assessment reading as `A-<n>` with
the literal text and the reading in this brief and in the closeout findings. Numeric findings
quote the counted line text and exact counting command (`wc -l`, `grep -c`).

Supervisor checks [routine+complex]: produce HASH_CHECK_EVIDENCE with
`sha256sum <inputs> > $Q/inputs.sha256`; run `sha256sum -c $Q/inputs.sha256`
before launch and after return. These are supplied results, not reviewer commands.
[complex] Freeze profile/map/inventory hashes and full commit messages
(`git log --format=raw`) before launch; compute the last hash after all other
artefacts are written. A changed hash after launch voids the round.

Select one alternative in each position. Emit zero or more findings numbered
contiguously from F{{ROUND_NUMBER}}.1, at most 12, each no more than eight lines. Each
non-CONCUR object reason cites a current finding or a failed closure row. CONCUR overall requires
zero findings and both object verdicts CONCUR. Otherwise use the matching
non-CONCUR overall verdict under `validate_review.py`.

You may say in `Recommended change:` whether the fix looks small or large. The supervisor alone classes cost; cost never changes severity.

Severity: BLOCKER means incorrect/unsafe/outside scope or a failed acceptance
criterion; MAJOR means acceptance depends on missing proof or a guessed
integration behavior; MINOR means polish that does not affect acceptance.
Flag a specialist-routing mismatch concretely. A minority opinion or lower
severity never grants permission to waive an acceptance gate.
