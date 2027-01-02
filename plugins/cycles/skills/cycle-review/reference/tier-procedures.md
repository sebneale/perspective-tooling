# Review procedures

[complex] Chain each successful action to `checkpoint.sh ledger`; stop on
failure. Split lines over 160 bytes or point to `$S/notes.md`. The helper owns
`ledger_rejected.txt` and abort-on-fail. `write` self-ledgers CHECKPOINT;
never tee it again.

[complex] Refresh regenerates the criteria→evidence map for the new head;
assert object identity with `sha256sum` of frozen diff and assessment before reuse.
[complex] Another actor's head/base move counts toward the two-refresh cap.
[complex] Our record commit does not count; report `post-review head move <sha>`.
[complex] Base-only refresh creates a new snapshot and merge simulation; an
unchanged PR diff needs no new reviewer call. Snapshot ceremony is complex-only;
the SKILL.md merge-step cap remains all-tier.

Promotion-class: read `Record head:` on hub default; a filing moving a chain head counts as a head move ([promotion](promotion.md#findings-and-records)).
Derive `<V>` from PR identity per SKILL.md, never the log. Filed `Record head:`
is the literal `git log -n1 --format=%H -- <report path>`, for readers to evaluate
on the PR branch, never a SHA, rev-parse value or this lookup's filing-time output.
No amend: that output precedes the record commit. Check that line contains the
literal command and `grep -E '[0-9a-f]{40}'` has no match.
`Author session:` equals `git log -n1 --format='%(trailers:key=Claude-Session,valueonly)' <head>`
or `unknown` if empty; freeze and compare, never copy another cycle's session.
D1 (PR branch in a foreign checkout): commit detached at the fetched `<remote>/<branch>`
tip in a separate record worktree (closeout.md; parent and count checks there); push
`<pushed-sha>:refs/heads/<branch>` (branch-pr-lifecycle.md). Before each commit re-read and ledger
the foreign checkout's stamp (`date -u`, HEAD, branch). After push show its
`git rev-parse refs/heads/<branch>` unmoved. Record commands and output lines
for each identity check, including the no-match result.

Choose the reviewer by effective track before applying the diff tier. With frozen CYCLE_TRACK_MIN, quick (off) has none at any tier, and standard and full always launch one. For docs-only use the routine reviewer procedures below: Sol pr-review if eligible, otherwise implementation-reviewer-sonnet. Without the binding docs-only uses the supervisor assessment.

Fix round (SKILL.md §3): after the fix commit is pushed, rerun the profile's
required checks on a `git archive` extract of that commit, and freeze
`git log --format=raw <base>..<fix-sha>`, before applying the small-correction rule or launching the required delta review. Checks taken
on the uncommitted fix worktree are not evidence for the pushed head.

The supervisor writes the commands file in the set, outside every worktree, and records its SHA-256 in the ledger before capture.
Every supervisor check rerun that a cycle-review assessment cites as evidence,
including fix-round checks, worktree reruns and cleanliness claims, must be captured
with `$PLAN_REF/exact_capture.sh`, the running release's copy (a PR that changes the
script is still captured with the running copy; its own copy is content the capture
corpus exercises inside the capture); ledger `sha256sum "$PLAN_REF/exact_capture.sh"`
once at framing, and record the capture file’s path and SHA-256 in the ledger. A
ledger line alone is not evidence for a rerun or cleanliness claim. Use a detached git
worktree at the full pushed SHA as the capture’s workdir; the Live gate's canonical
claims are the exception stated under Live gate below. When a check requires a
`git archive` extract, create the extract with a literal command inside the same capture:
`git -C <worktree> archive <full sha> | tar -x -C <absolute dir outside the worktree>`;
`pipefail` covers both sides of the pipeline. Run the extract’s checks using literal
absolute paths inside that capture, and keep command logs outside the worktree.
Read the recorded command exits as well as the capture result: `CAPTURE OK` attests to
the capture’s head and cleanliness conditions; a recorded nonzero check exit is not a
passing check. Captured lines must not leave background jobs running: the script
terminates each line's process group once the line exits and fails the capture on a
survivor, but a line that starts its own process group or session (`set -m`, `setsid`)
is not contained. Two further residuals are documented, not contained: under a
controlling terminal a line that reads `/dev/tty` stops and the capture waits
indefinitely, and a SIGKILL to the caller's process group does not reach a running line.

The fix brief names manifest regeneration and the quotation sweep when
bundle text changes. The supervisor regenerates generated artefacts after
applying the fix; a docs-helper never edits them. Record the pushed fix
SHA with each refreshed check claim before closure.

For every cycle-review explicit run, follow the [failure-mode rows](../../cycle-plan/reference/failure-modes.md). For a verified `version-not-validated` refusal, including a probe, report the RUN line and hold for the approver. Do not relaunch. Other probe refusals or failures take precedence over the generic rows. Stop for the approver. Apply the corresponding row for `held`, `quarantined`, `done/untrusted` or `done/drift`, verified `done/refused`, `done/failed` or `done/invalid`, and non-probe wrapper refusal (`refused/wrapper`). Only `done/completed` proceeds to `gate.sh`.

The fix worktree is the fixed path
frozen at framing. Current-set cleanup is by the same live set’s supervisor after worker termination
(Codex lane: see Worker termination below) and staged-patch freezing with sha256 and application or recorded
rejection, using that set’s ledgered creation/HEAD; changes beyond the frozen patch stop for the approver.
A later round creates it fresh at the new PR head; a same-set leftover may be removed only after worker
termination for the prior attempt and when the same ledger records creation and the prior attempt’s
frozen/applied/rejected or stale-attempt disposition covers its changes. Stale-set reclamation of a
different set’s path requires ledgered creation/HEAD, that set no longer live, worker termination for
every attempt whose frozen prompt or brief names that path as workdir, and cleanliness or recorded
disposition covering its changes. Worker termination: for a current-set Codex attempt,
`explicit_run.sh status "$S" <id>` reports `RUN … done/…` or `RUN … quarantined`; a verified
`done/refused` terminates without an exit file. For another set's attempt that has
`<id>_run_spawn.json`, that set's ledger records `RUN <id> done/…` or `RUN <id> quarantined`, its
`<id>_run_verdict.json` or `<id>_run_quarantine.json` is present, and
`explicit_run.sh peek "<that set>" <id>` reports `peek/settled`.
For another set's attempt, conclude that no worker ran only when all four observations agree.
That set's ledger contains `RUN <id> refused/wrapper cmd=launch why=<reason>`.
`<id>_run_request.json` is absent. `<id>_run_spawn.json` is absent.
`explicit_run.sh peek "<that set>" <id>` reports `peek/gone`.
A request or spawn record rules out this case.
Beside such a refusal and with no request or spawn record, an `<id>_stdout.log`, an
`<id>_exit` or a recorded pid number shows an earlier launch outside explicit run and stops
for the approver.
A refused second launch can share an ID with
a live first worker. An old refusal without `cmd=` stops for the approver.
For another set's attempt
launched before explicit run (no `<id>_run_request.json`, no `<id>_run_spawn.json` and no ledgered
`RUN <id>` line), that set's recorded exit file is present and its recorded pid is no longer alive.
`peek` is the only client call made into another set; never call `explicit_run.sh status`,
`wait` or `launch` there.
Any other state stops for the approver. A Claude-lane
attempt has returned (current set) or belongs to a set no longer live (other set). A set is no longer
live only when its RESUME `Next:` starts
`complete` and its ledger records `CLEARED set-registrations`, or its ledger records an approver
closure line `closed by <approver> <UTC>`; a set whose `Next:` starts `HELD`, `stopped at` or
`incomplete` is live. A stale-attempt disposition is a ledger line of the owning set naming the
attempt, the path, its HEAD, the sha256 of the staged binary patch of the changes it covers and
whether they were frozen, applied, rejected or abandoned; removal requires a fresh measurement whose
patch sha256 matches it. Unknown ownership, dirty unrecorded state, a non-worktree path or any other
unmet condition stops for the approver in both cases; never force-remove on
membership alone. Both fix lanes use the staged name-status measurement and frozen binary patch below,
with sha256 before exact-path application; checks on the pushed head, not the worktree, remain the
evidence. Review fixes follow cycle-review §3’s post-push changed-criteria re-verification and supervisor closure or delta review; the `implementation-worker` report contract preserves pre-application independent cross-review for
cycle-implement items only.
Prove canonical-repository membership with `git -C <root> worktree list --porcelain`
and ownership from ledgered `worktree add <path> <sha>` creation and HEAD.
`checkpoint.sh worktree "$S" take <path>` comes before both, in every round, and enforces part of these rules;
after the last fix round remove the worktree and run `checkpoint.sh worktree "$S" give <path>`
([fixed worktree holder](../../cycle-implement/reference/boundaries.md#fixed-worktree-holder)).
Only after the applicable cleanup or reclamation checks may `git worktree remove --force`
and `prune` run; then `git worktree add --detach <path> <PR head>`, ledger creation
and HEAD, and verify HEAD and cleanliness. A Codex worker requires the framing
`fix_lane=codex` decision; a round briefed to the `implementation-worker` fallback creates
no fixed fix worktree (sol-helper.md). Unlaunched-path rule: a fixed fix worktree created in the
current round with no attempt launched in it (Sol found unavailable before launch) needs no worker
termination test. No attempt was launched only when the same ledger records no `launched` line, task
id or pid for that path in this round and no frozen prompt or brief naming it as workdir was
launched. After `git add -A`, a fresh `git diff --cached --binary <PR head>` must be empty, and the
same ledger must record its creation/HEAD and a disposition line naming the round, the path, its
HEAD, that sha256 and `abandoned` before `git worktree remove --force`. A launch record, a non-empty
measurement, a missing creation line, unknown ownership or a non-worktree path stops for the
approver, as does such a path found as a leftover in a later round. Never add trust, borrow
another lane's worktree or use `--skip-git-repo-check`.
Both fix lanes run `git add -A`, measure `git diff --cached --name-status <PR head>`,
apply the fix-round check below,
and freeze `git diff --cached --binary <PR head>` with sha256. Every path outside
the brief, including newly created untracked files, rejects the fix before
exact-path application. For a Codex worker, log that with `explicit_run.sh reject "$S" <id> --why write-scope`.

Widened paths and extension rounds (autonomy.md §2, review MAJOR extension): before a round's brief is frozen the
supervisor lists each widened path in the brief's path list as `<repository-relative path> — widened for <finding id>`,
checks it against every inlined denylist row and read-scope exclusion (worker-routing.md's normal form) and re-applies
the tier table to the PR diff plus the widened paths, and records `widened: <finding id> <path> — <reason>` with both
results in `state.md` and the ledger. A match or a higher tier means the path is not widened. The measurement and frozen
patch above are unchanged: a path in neither the ordinary list nor a recorded widened line rejects the fix. The delta
re-review brief names the widened paths and their finding ids in its purpose fill. Before each of rounds 5 and 6 record
`extension: round <n> of 6 — <finding ids>` in `state.md`; checkpoint before round 5.

**Live gate (all tiers).** When the profile requires a live probe for a touched
surface, the assessment's `Gates: Live` is met only by a recorded disposable-session
probe: enablement at the real projectPath, or packaging from an extract with
`--plugin-dir`. Store each attempt under `$S/probe/<head12>_a<k>/`. Start `k` at 1
and apply `test ! -e … &&` before creating each directory. Preserve earlier attempts and
hashes. Every Live line names the full tested head SHA and attempt. A rerun after
checkout correction or a pushed fix head uses a new attempt directory.

For a packaging attempt, freeze the runner script in `cmd.txt`, its stdout in
`out.txt` (the step transcript including echoed exits), and its exit in `rc.txt`.
Save the disposable Claude process's stdout in `stream.jsonl` and its stderr in
`stderr.txt`. Keep the applicable captures and comparison with these files. An
enablement attempt keeps the files the profile's enablement probe names, plus its
canonical pre/post captures and their comparison. Keep each attempt's summary and
hashes with its files, and ledger the hashes.

For enablement, canonical HEAD must equal the PR head and `git status --porcelain`
must be empty. Never move canonical for the probe. If the precondition fails, record
`Live: unavailable — canonical not at <head>; head=<head> attempt=<head12>_a<k>`.
A failed or unavailable probe is never a pass.

Prove the enablement precondition, the enablement post-probe check that canonical
is unchanged (the profile's canonical-unchanged criterion), and the packaging
attempt's canonical captures and `canonical_before`/`canonical_after` comparison
(conditions 6 and 7 below) with the attempt's frozen `cmd.txt`, recorded outputs
and ledgered hashes. For enablement,
also compare pre/post captures of canonical. For canonical immutability use plain
`checkpoint.sh capture "$S" --compare <before> <after>` without `--expect-head`. Plain comparison
includes the recorded HEAD lines, so a moved canonical HEAD reports `DIFFERENT`.
Never run `exact_capture.sh` with canonical as its workdir: its ignored-inclusive
clean count would fail on local ignored files.

For packaging, bind the tested release SHA with the literal `git archive <full sha>`
command and the count line for that SHA and extract. A pass requires all seven:

1. `rc.txt` is present and records `rc=0`.
2. The archive step exits 0.
3. The frozen runner sets `pipefail` (e.g. `set -uo pipefail`), each count pipeline
   has its own retained `exit=0`, and the two counts match. Passing a count inside
   `$(…)` to `echo` masks its exit and does not qualify.

   Count one unit per non-directory entry within the frozen archive pathspec:
   `git ls-tree -r --format=x <full sha> [<archive pathspec>] | wc -l` for source and
   `find <extract> ! -type d -printf x | wc -c` for extract. A tracked symlink counts
   once on each side, and a newline in a filename cannot shift either count. Use
   the same convention for the attempt and every recount. An archive of only
   `plugins/cycles` with `--strip-components=2` counts that pathspec (132 entries
   at `6836fc6d`).

   Use the `git ls-tree` recipe only for a whole-tree archive or literal
   root-relative paths. It does not expand the wildcard pathspecs accepted by
   `git archive` and would count zero. For a patterned archive, the frozen runner
   must name a source count with the same selection semantics as `git archive`.
   Reuse it for the recount. Without it, claim no pass.

   At `6836fc6d` the whole tree holds 1424 entries, all regular files (1389 at
   mode 100644, 35 at 100755), with no gitlink and no `.gitattributes` export rule.
   If either appears, restate the count condition before using it.
4. The transcript records the disposable Claude child's exit as 0.
5. The stream shows a non-error result and names the expected plugin, version,
   skills and agents. That plugin's reported path must equal the resolved
   `--plugin-dir` argument inside this attempt's extract (`<extract>/plugins/cycles`
   for a whole-tree archive). A cached path for that plugin fails this condition.
   Other plugins the session loads do not affect this condition.
6. The canonical before and after captures both exit 0.
7. The canonical comparison reports `IDENTICAL`.

The seven conditions require `cmd.txt`, `out.txt`, `rc.txt`, `stream.jsonl`,
both canonical captures and their comparison. Retain `stderr.txt` for the record.
If any of the required files or step evidence is missing, record the gap and claim
no pass.

For supervisor rechecks, follow the all-tier check-rerun rule above. Run the
running release's `$PLAN_REF/exact_capture.sh` in a detached worktree at the full
pushed SHA. Save the capture beside the frozen attempt in a new directory such as
`$S/probe/<head12>_a<k>_recheck<j>/`. Use literal absolute paths in the commands
file, including the helper path. The capture rejects `$(…)`, parameter expansion,
backticks and `~` expansion. Each capture record has its own `$ ` command line,
output and `exit=`. The capture's inherited `pipefail` covers both sides of each
count pipeline. A separate `set -o pipefail` line runs in its own subshell and
does not affect later lines.
Keep Live-gate canonical claims grounded in the frozen attempt evidence.

A packaging recount reads the original extract in place without altering it. A
fresh extraction is a new probe attempt `$S/probe/<head12>_a<k>/`. It keeps the
attempt files, meets the seven conditions in its own right, and its frozen `cmd.txt`
holds the literal `git archive` extraction command. For enablement at the real
projectPath, capture only the commands its evidence uses.

Installed-plugin listings
(`claude plugin list`) are not evidence of which projectPath an entry applies to.
Compare the fresh probe's plugin path/version with the installed entry for this
projectPath; R-1 records the running identity separately and accepts and reports
documented pre-cycle divergence without changing the governing release.
The probe never installs or updates a plugin.

[complex] Before reviewer launch record profile/map/inventory hashes and full
commit messages (`git log --format=raw`); compute the last hash after all other
artefacts are written. A changed hash after launch voids the round.
[complex] Freeze every remote branch/PR inventory read as
`$S/inventory_<stamp>.txt`, stamp from `date -u +%FT%TZ`, in addition to framing's
`record-branches.md`. All tiers cite file + stamp for server-existence/untouched claims.

**Forge-read provenance (all tiers).** For each forge read the assessment cites
(status, PR, approvals, protection, inventory), keep and cite each contributing
request record with its response body, including every page and both protection
sources. Record method, request path with query and any full SHA, HTTP status and
UTC read time. Omit credentials and authorization headers. With no response, record
method, path, UTC attempt time and failure, and mark the read unavailable. An op
receipt qualifies only if it maps every contributing exchange to these fields. A
read whose transport does not expose these fields yields no qualifying record:
repeat it through a transport that records them, or mark it unavailable. Never
infer a field. A branch inventory taken over git transport (`git ls-remote`) is
not a forge read under this rule: cite it by file and stamp under the inventory
rule above. A forge API listing, such as open PRs, is a forge read.

`$Q = $S/snapshot<n>/` is review round `<n>`'s directory and `<a>` its launch attempt (cap 3, SKILL.md §3).
[routine+complex] Produce `$Q/briefa<a>.md` by quoted substitution; before launch
`grep -c '{{' $Q/briefa<a>.md` must print 0 and `test -e` must pass for every
path the reviewer may open, never a withheld path. Edits after freeze restart the round.
[routine+complex] Fill READ_ONLY_WORKTREE_AND_HEAD with the inspection worktree's
absolute path and full head SHA (`complex`), or with the literal text
`none — fetched objects only: resulting changed files under <$Q>/source/
(from <head>); patch at <patch path>` with `<$Q>` (the absolute snapshot
directory), `<head>` (the full head SHA) and `<patch path>` substituted when
the tier has no inspection worktree (`routine`); write that fill on one line. Before launch no
`<$Q>`, `<head>` or `<patch path>` token may remain in the frozen brief. On `routine`,
`grep -c -F 'fetched objects only' $Q/briefa<a>.md` must print 1 and
`grep -F 'fetched objects only' $Q/briefa<a>.md | grep -c -e '<\$Q>' -e '<head>' -e '<patch path>'`
must print 0.

At framing, use the frozen read policy and read scope for exclusions.
Check names only before the tier is known and before any source or patch read.
Stop for the approver if the fetched repository itself, in its written or resolved form, equals or lies inside an exclusion.
Match each repository-relative name from [tracks.md](../../cycle-plan/reference/tracks.md)
against the exclusions in worker-routing.md's
normal form for the fetched repository's top, in lexical and resolved forms.
Also run `git diff --name-status -M -C --find-copies-harder -l0 -z <base>...<head>`.
This reports names and status only. Match both names of each rename or copy,
including an unchanged copy source. Withhold every match. If the old path is
withheld, withhold the new path too. Git finds pairs by similarity and can
miss a heavily rewritten file.

Repeat the repository stop and both name checks for every new base or head,
before any patch of that range is produced or read: a refresh, a fix round,
a base move and the re-read before a merge. In a fix round, first check the
staged fix against the PR head with the staged commands in tracks.md, before
the fix patch is frozen or read. This holds with or without a Tracks row.
Then replace the filtered patch and the withheld list. A name once withheld
stays withheld in this set. Every later brief carries the current list.
A later check stops again only for a name or repository that no numbered
addendum of this set covers. Otherwise continue with the refreshed filtered
patch and list.

On a match at any tier, including `docs-only`, follow the stop in tracks.md
if the profile's Tracks row is active, valid or not. If the set does not
exist yet, create it first, so that the stop has a ledger and a hand-off.
Without such a row, continue with the filtered patch and the withheld list.
Without a match, keep the usual `docs-only` procedure. For all other reviews,
immediately after matching, produce the filtered CHANGE-SET patch with every
exclusion pathspec below, even for exclusions the PR does not touch. Add a
separate `':(top,exclude,literal)<path>'` for each withheld name, including
each withheld rename or copy destination. Freeze this patch in the set as
soon as the set exists. In the brief, identify the filtered patch
and list all withheld names repository-relative in READ_SCOPE_AND_DENYLIST.
Neither supervisor nor reviewer may open, hash, stat or test a withheld path.
No withheld content may reach either in any read.
After a match every merge check uses `git merge-tree --write-tree --name-only <target> <head>`,
which prints the tree ID, file names and conflict messages but no file
content, and exits 1 on a conflict. The three-argument form prints content.
In a scratch merge never open a conflicted withheld path.
On `complex`, neither may open it in the inspection worktree either.
Only on `routine`, materialize each changed path outside the withheld list
as it exists at the head (skip deletions, which the patch shows), with
`git -C <fetched repository> show <head>:<path> > $Q/source/<path>` after creating
its parent directories under `$Q/source/`, and list every materialized file in
`$Q/inputs.sha256`. The pre-launch `test -e` check covers only paths
the brief gives the reviewer to open. Check named set-root files and the patch,
plus materialized files on `routine` or the inspection worktree on `complex`.
Never test a withheld path. A reviewer needing other source raises
a finding naming the path; the supervisor adds it only in a new attempt (edits
after freeze restart the round).
Fill WORKTREE_SEARCH_RULE with `none` on `routine`. On `complex`, first check the
worktree path itself against every inlined denylist row and read-scope exclusion;
a worktree that matches is never named; recreate it outside the exclusion before
freezing, or stop for the approver. Then name each clean root inside it only after
worker-routing.md's clean-root standard (tree-top, root, symlink and typed-listing
checks, taken against that worktree as the last step before freezing), recording
the commands and results in `$Q/clean_roots.txt`; then write the negated filter
literally for every other worktree search (one brace set for Grep, one `-g '!<row>'`
per row for `rg`) from every inlined row and read-scope exclusion in
worker-routing.md's normal form for the worktree root. Include withheld
destinations in the clean-root checks and search exclusions too.
Copy worker-routing.md's rule for rewriting exclusions to another search root into the same field.
In READ_SCOPE_AND_DENYLIST, label and list the exact Git exclusion pathspecs
the Codex reviewer must carry, including the literal pathspecs above.
For every denylist row and read-scope exclusion, derive the glob pathspecs from the normal form the withheld
match uses (worker-routing.md), for the fetched repository's top and each named checkout, in
lexical and resolved forms: first expand any `{…}` into separate rows, and make an absolute
row whose written or resolved form lies inside the fetched repository or a named checkout
relative to it. Then a normal-form row `**/<rest>/**` gives `':(exclude,glob)**/<rest>/**'`, and
any other normal-form row `**/<rest>` gives both `':(exclude,glob)**/<rest>'` and
`':(exclude,glob)**/<rest>/**'` (`/logs/` gives `':(exclude,glob)**/logs/**'`; `.env.*` gives
`':(exclude,glob)**/.env.*'` and `':(exclude,glob)**/.env.*/**'`). The list errs toward
excluding more, never less (D-F1102-15). Write `none` only when the brief has no exclusion.
[routine+complex] Name every set-root file the brief cites by absolute path and list
it in `$Q/inputs.sha256`. For every forge read the assessment cites, the reviewer
round’s snapshot must supply each response body and its request record within the
reviewer’s declared read scope and list both in `$Q/inputs.sha256`. For a request
with no response, supply and list the failed request’s record.
[routine+complex] Supply HASH_CHECK_EVIDENCE using
`sha256sum <inputs> > $Q/inputs.sha256`; run `sha256sum -c $Q/inputs.sha256`
before launch and after return.

Follow the `Answer stamp:` rule in
`../../cycle-checkpoint/reference/next-session-template.md`: at framing,
commission.md records `Answer stamp: <ISO>` from transcript tool-result time,
or `~<ISO>` when hand-typed; NEXT cites that field.

`d6_stop_locus_table_split_first` — At STALL-STOP or STALL-CHURN in the PR review loop, copy the stall table for every part with its introduced counts and all three closing lines. Name unreviewed parts as not yet reviewed.
Recommend from the table and offer “Split the unstable part out” first. Splitting a path group with an open BLOCKER requires a numbered addendum naming `<gate name>-SPLIT` and its ID, for example S2.F2.1.
