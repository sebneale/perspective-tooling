# Implementation throughput

Use this reference when gathering evidence for an implementation item.

## Tested-bytes provenance

Run `tested_bytes.sh <worktree> <parent> <frozen-patch>` with the Git worktree top,
the 40-character lowercase hex parent resolving to a commit, and the readable
regular patch file frozen in Step 2.5. The helper sets `LC_ALL=C` and
`GIT_OPTIONAL_LOCKS=0`. It reads the worktree and index without writing files,
staging changes or refreshing the index.

| Field | Measurement |
|---|---|
| `frozen` | SHA-256 of the frozen patch file's bytes |
| `staged` | SHA-256 of `git diff --cached --binary --no-ext-diff --no-textconv --no-color <parent>` in the worktree |
| `unstaged` | Byte count of `git diff --binary --no-ext-diff --no-textconv --no-color` in the worktree |
| `untracked` | Count of NUL-delimited entries from `git ls-files --others --exclude-standard -z` in the worktree |
| `parent` | Supplied parent commit identifier |

```text
TESTED-BYTES <match|mismatch> frozen=<64hex> staged=<64hex> unstaged=<bytes> untracked=<count> parent=<40hex>
```

The helper prints one line and exits 0 with `match` when the hashes agree and
both counts are zero. Otherwise it exits 1 with `mismatch`. Usage or environment
errors exit 2 with empty stdout and one `ERROR <reason>` line on stderr.

A commands file for `exact_capture.sh` is written by the supervisor in the set,
outside every worktree. It holds only verification commands that the manifest,
the plan or the profile names. Record its SHA-256 in the ledger before capture,
because the script runs every line.

For each item check, record the helper line in the capture header immediately
before the run and again after the run immediately before the exit code.
Before citing the capture, verify the command and HEAD, require both lines
to report `match`, and compare each `frozen=` value with the attempt's ledgered
change-set hash. Cite the path and full SHA-256 of the completed capture.
The supervisor records each measurement in the ledger as
`tested-bytes <attempt-id> <check-id|measure> <pre|post> <match|mismatch> staged=<12hex>`.
For a check with no item change set, record `tested-bytes: n/a — no item change set` in the header.

The perspective-tooling repository provides `scripts/cycle_checks.sh <out-dir> <prefix> --tested-bytes <worktree> <parent> <frozen-patch>`
to run the repository checks in the supplied worktree and capture both measurements.
Elsewhere, the supervisor writes both helper lines directly into the capture.
In Step 2.7, run the helper on the item worktree against the Step 2.5 parent and
frozen patch. On `mismatch`, return to Step 2.5 to remeasure and reassess before review.

## Per-phase estimate

When the supervisor ledgers `framed`, take the UTC time with `date -u +%FT%TZ`.
With the first estimate, write one line `ESTIMATE framed <UTC time>` to both
the ledger and `$S/estimate.md`. After framing, count the items in `$S/manifest.md` by commissioned phase and in total.
Then take up to the three most recent implementation sets under the same scratch
parent that each have at least two ledgered item commits. In the owning repository,
read each `item<k> commit` timestamp with `git log -1 --format=%cI <hash>`.
Compare timestamps as instants because `%cI` carries an offset.
Within each set, measure the elapsed hours between consecutive item commits.
Pool those intervals and use their median as the prior pace. In `src`, give the
date of the most recent contributing set.

Print one line per commissioned phase and one total. Record the same lines in
the ledger and `$S/estimate.md`. Keep each estimate line within 160 bytes.

```text
ESTIMATE phase <p>: items=<n> pace=<h.h>h/item src=<prior:<set date>|none> est=<H>h [range=<lo>-<hi>h|rough]
ESTIMATE total: items=<N> est=<H>h basis=<items-only|prior> advisory
ESTIMATE refresh after item<k>: phase <p> remaining <n> items ~<h>h; commissioned remaining <N> items ~<H>h (set pace <x>h/item over <s> items)
```

Multiply the item count by the median pace. With four or more intervals,
compute the 25th and 75th percentile paces using inclusive quartiles with
linear interpolation. Multiply both by the phase item count for the range. With fewer intervals, mark the figure `rough`. Without a pace, give
the counts, use `pace=unknown src=none`, and write
`est=unknown — first figure after two committed items` for both phase and total.

Refresh after each item commit starting with the second, and at phase close.
Measure the first interval from the recorded `framed` time to the first item commit time and each
subsequent interval between consecutive item commits. Count elapsed time for
reworks, reviews and waits. Drop any interval containing a ledgered approval
or terminal stop. The first refresh replaces the prior. Use the current set's
median retained interval times the remaining item counts, with `s` equal to
the number of retained intervals. Append every refresh to both `$S/estimate.md` and the ledger.
If all intervals were dropped, keep the remaining counts and use `unknown` for
both hour figures and the pace. The figure returns with the next retained interval.

```text
ESTIMATE refresh after item2: phase 1 remaining 2 items ~unknown; commissioned remaining 2 items ~unknown (set pace unknown over 0 items)
```

**Prior-backed.** One prior set supplied intervals of 1, 2, 3 and 4 hours.
The median is 2.5 hours and the inclusive quartiles are 1.75 and 3.25 hours. For four items:

```text
ESTIMATE phase 1: items=4 pace=2.5h/item src=prior:2026-12-12 est=10h range=7-13h
ESTIMATE total: items=4 est=10h basis=prior advisory
```

**Counts only.** A four-item commission has no qualifying prior set:

```text
ESTIMATE phase 1: items=4 pace=unknown src=none est=unknown — first figure after two committed items
ESTIMATE total: items=4 est=unknown — first figure after two committed items basis=items-only advisory
```

**Second commit.** In that commission, item1 lands one hour after framing and
item2 three hours later. Both intervals count, so the remaining two items
take an estimated 2 × 2 hours:

```text
ESTIMATE refresh after item2: phase 1 remaining 2 items ~4h; commissioned remaining 2 items ~4h (set pace 2.0h/item over 2 items)
```

The estimate is advisory. It causes no stop, hold or gate and never changes
commissioned scope. Changing commissioned phases requires the approver's
numbered addendum. End the estimate with this line:

to cut phases, say so: it is recorded as an addendum

## Generated facts

For every item or PR assessment and fix brief, run:

```text
rounds.sh facts <S> --base <sha> --head <sha> [--repo <id>] [--cites <file>] --out <S>/<id>_facts.md
```

Use full commit IDs and a fresh output name. Supply the repository ID for a member repo. Optional cite rows are `<path>:<line> <needle>`. Read counts, file lists and capture citations from the generated tables. For a PR, use its actual base and head commits.

For an uncommitted item, set both `--base` and `--head` to the parent commit to match the captures’ `HEAD:` headers. Identify the frozen patch and tested bytes in the assessment. Omit all `+N/−M` figures and give a file count only on a line citing the matching capture. After committing the item, generate a second facts file from parent to item commit for the record of the change.

In both documents write `facts: <facts file path> <sha256>` on its own line. On each ran/passed claim cite the matching head's row as `[capture: <path> <sha256>]`. Regenerate at every new head and freeze the facts and comparisons separately for that head. Before freezing any assessment, export the bound CYCLE_PYTHON and run `rounds.sh facts --verify <assessment> <facts>`. This call has no set path. Correct every failure first. In each fix brief name the supervisor's check of each new normative sentence against the code path that implements it.

### Assessment claims

Before freezing an assessment, read it once as its reviewer will. `facts --verify` checks counts and citations, not whether the evidence shows the claim.

- Each statement that something ran, passed, matches, is unchanged or is absent cites a capture kept in the set. Where a reviewer will read the assessment, put that capture, or a bounded extract that names the full capture's path and SHA-256, on the list of evidence paths for the review prompt. Unfiltered logs and protected data stay out. A claim whose capture the reviewer is not given reads as unsupported.
- The capture shows that statement and not a narrower one. A substring check does not show that a sentence is correct. A subset of the test files is not the suite. A pass at an earlier attempt's bytes is not a pass at this attempt's.
- Say what a check does not establish, and name an earlier failing run of the same check with what changed since.
- For a rework attempt, map every criterion to this attempt's bytes again. Do not carry a result forward from the superseded assessment. Exceptions: an assessment-only revision whose change-set hash is unchanged, and a correction for which review-round.md or SKILL.md step 2.7 (MINOR corrections) requires only the affected checks. Name the earlier capture and the hash it covers.
- State each gap the implementer's report disclosed with its disposition, each mandated behaviour that has no test, and each criterion that rests on reading the code and not on a run. A check of claims against captures does not find these.
- Remove a statement that something ran, passed, matches, is unchanged or is absent when it has no such capture, or mark it unverified and name the gap. A statement that rests on reading cites the file and lines.

`d6_stop_locus_table_split_first` — At STALL-STOP or STALL-CHURN in the implementation loop, copy the stall table for every part with its introduced counts and all three closing lines. Name unreviewed parts as not yet reviewed.
Recommend from the table and offer “Split the unstable part out” first. Splitting an item with an open BLOCKER requires a numbered addendum naming `<gate name>-SPLIT` and its ID, for example item2/F2.1.
