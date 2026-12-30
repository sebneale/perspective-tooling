# Checking a Sol evidence pack

The cycle-review supervisor uses the checker only in the Sol lane. The collector lane keeps its
own guarded hash pipes and is never passed to `check`.

```text
evidence_check.sh render <searches.json> [--brief <evidence_brief.md>]
evidence_check.sh check <searches.json> --pack <evidence.md> --out <new dir> [--brief <evidence_brief.md>]
```

## Frozen input

Freeze and ledger the SHA-256 of the version 1 JSON before freezing the brief. Use this shape:

```json
{
  "version": 1,
  "purpose": "review",
  "repo_path": "<absolute path>",
  "head_sha": "<40 or 64 lowercase hex digits>",
  "merge_base": "<40 or 64 lowercase hex digits>",
  "pathspecs": [".", ":(exclude)<directory>/", ":(exclude,glob)<glob>"],
  "searches": [{"id": "M1", "mode": "regex", "pattern": "<changed symbol>"}],
  "no_search_reason": null
}
```

1. Validate input before any Git call. Reject unknown keys, missing required fields, wrong
   types, invalid SHAs and strings containing newline, NUL or an unpaired surrogate. The version
   must be the integer 1. Every review uses `purpose` `review`, supplies `merge_base` even for
   zero searches and runs `check` with `--brief`. Omitting that option gives
   `ERROR input: brief required`. Only corpus and diagnosis use `standalone`, which may omit
   `merge_base`. Never accept a standalone result as review search evidence, even with `brief=ok`.
   The first pathspec must be `.` and each later one must start with `:(exclude)` or
   `:(exclude,glob)`. The supervisor owns their completeness. Search IDs run consecutively from
   `M1` in array order, without a count limit. Each pattern is nonempty. Mode is `fixed` or
   `regex`, and a regex cannot start with `-`. With searches, the reason must be null.
   With an empty array, use `searched path excluded`, `searched path not a tree top`,
   `candidate checkout not verified` or `no changed symbol`. Use an absolute `repo_path` except
   when REPO_PATH is excluded. Then use null, zero searches and `searched path excluded`.
   Apply the brief bindings and rendered comparison below in this step.
2. For `check`, after step 1 require `--out` to be a fresh path. An existing path gives
   `ERROR out: exists`. With zero searches require the G12 mention sentinel during comparison.
   Git access follows `repo_path`. A null path skips all Git calls and gives `hashes=off`.
3. For a non-null path, compare its realpath with Git's `rev-parse --show-toplevel` or, for a
   bare repository, with `--absolute-git-dir` after `--is-bare-repository` returns true.
   A working-tree subdirectory, its `.git` directory or a bare repository's subdirectory fails.
   With searches this gives `ERROR input: not a tree top`. With zero searches it gives
   `hashes=off` and skips further Git calls.
4. At a verified top, `rev-parse --verify --quiet <sha>^{commit}` must return the frozen SHA
   for the head and, when supplied, the merge base. A failure gives `ERROR git`.

## Rendering and brief comparison

Plain `render` makes no Git call, writes no file and exits 0 on success. Line 1 gives the
Q-quoted pathspec list, or `none — searched path excluded` for a null path. The following lines
give the canonical labeled commands, or one `none — <reason>` value. Paste these values unedited
as specified in [the brief](evidence-brief.md).

With `--brief`, bind the head to the brief's PR head and each non-null path to its
`Local objects:` path. A mismatch gives `ERROR input: brief binding`. For review only, require
the PR line's merge base to equal the JSON value or return `ERROR input: merge base`.
Compare the `Exclusion pathspecs:` value and the adjacent `Exact command(s):` field byte for
byte in rendered order. Strip the four-space command indentation. With zero searches take the
inline value. Extra, duplicated, misplaced, reordered or missing lines and pathspec drift fail.

Require `render --brief` to print `BRIEF ok` (exit 0) before launch. On a difference it prints
`BRIEF drift: line <n>` (exit 1). Count positions in the rendered sequence starting at 1 for
the pathspec value and k+1 for the `M<k>` line (2 for the zero-search value). Report the first
difference, or the shorter length plus one for a strict prefix. A pre-launch correction freezes
a newly named JSON or brief and ledgers its SHA-256. After launch, `check --brief` compares the
same frozen files and reports any rendered difference as `ERROR input: brief drift`.

## Re-runs and saved files

After preflight, create `--out`. Run each search with closed stdin and argv built directly
from the JSON using the renderer's Git options. No shell executes brief or pack text. Every
Git call retains host Git configuration, removes inherited `GIT_*` variables except
`GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` and `GIT_CONFIG_NOSYSTEM`, and sets
`GIT_NO_REPLACE_OBJECTS=1` and `GIT_NO_LAZY_FETCH=1`.

Save all re-runs before comparison. For each ID, save raw stdout in `M<k>.out` and nonempty
stderr in `M<k>.err`. Write `commands.txt` byte-identical to plain `render` stdout. Any stderr
or exit outside 0 and 1 gives `RERUN-ERROR`. A line lacking the frozen `<head_sha>:` prefix or
with an undecodable C-quoted path gives `RERUN-UNPARSEABLE`. Either stops the whole check
before matching, mention or hash work. Save `rerun.tsv` and `SHA256SUMS` and report
`ERROR rerun` with the fault and IDs (`RERUN-ERROR` takes precedence).

Otherwise run the inventory and blob reads when enabled. A failure saves what exists plus
`SHA256SUMS` and returns `ERROR git` without a hash table. On success, compute verdicts and
write the remaining files. All TSV files have no header row. In column order:

- `rerun.tsv` holds ID, mode, exit, stdout line count (newline count), stdout SHA-256 and verdict.
- `mention-paths.tsv` holds listed/unlisted, changed/unchanged, re-run IDs and printed path.
- `hashes.tsv` holds status, SHA-256 or `none`, and printed head-side path. Both path tables
  use Git's C-quoted form when needed.
- Write `SHA256SUMS` last in `sha256sum` format, covering every other saved file in name order.

## Search comparison

Apply the first matching verdict for each frozen ID using the [pack grammar](evidence-brief.md).

| Verdict | Condition |
|---|---|
| `MISSING` | No block for this frozen ID in the parsed Docs touched section. |
| `MALFORMED` | G3–G7 structure fails (including a duplicate or out-of-order label, invalid headers, fence or line prefix), or a `first` block lacks a nonempty `- M<k>: <text>` bullet under `## Gaps`. |
| `NOT-FROZEN` | The block's command differs from the rendered command after removing its label. |
| `MATCH` | For `complete`, both exits are 0, the re-run has at most 200 lines and all quoted lines match byte for byte in order. For `empty`, both exits are 1 and re-run stdout is empty. |
| `TRUNCATED-OK` | For `first <q> of <n>`, n equals the re-run count, n > 200 and q = 200. For `first <q> of unknown`, 1 ≤ q ≤ 200 and q is less than the re-run count. In both cases, both exits are 0 and the fence holds exactly the first q re-run lines in order. |
| `DIFF` | Every remaining case, including `error`, inconsistent exit/output claims, differing lines or order, oversized complete output or incorrect truncation. |

An unfrozen M label is `EXTRA`. Set `malformed=pack` for missing or repeated Docs touched,
Changed or Mentions sections, or if Changed and Mentions do not bracket the frozen blocks in
that order. Changed requires at least one path bullet or a sole `- none`. An empty path fails.
Ignore non-bullet notes in Changed and Mentions. Check sentinels before parsing citations.
With frozen searches, use citation bullets or a sole `- none`. With zero searches, require
exactly `- none — no mention search ran: <reason>` with the frozen reason byte for byte.
Empty Mentions, a wrong or repeated sentinel, or a sentinel beside citations sets
`malformed=pack`. A pack-level fault retains the individual verdicts in `rerun.tsv`.

## Mentions

Count malformed citation bullets in `mentions=`. For each `- M<k>[,M<j>…]: <path>` bullet,
compare path identity after C-unquoting. A changed path, or a path absent from any cited ID's
quoted fence or its re-run, counts once for that citation. A remainder-only hit in a truncated
search is available to the supervisor as a supplement and cannot support a pack citation.

Classify every row of `mention-paths.tsv`. Each distinct path in a re-run or parsable citation
has one row. Listed means cited in Mentions, changed means in the inventory, and IDs name every
re-run containing the path (comma-separated, or `-` if none).

| Row | Checker | Supervisor |
|---|---|---|
| listed, unchanged | Counts citations failing the fence or re-run test in `mentions=`. | Record a non-documentation path as a coverage discrepancy. |
| listed, changed | Counts the citation in `mentions=`. | Record the changed path cited as unchanged. |
| unlisted, changed | No count. | Reconcile with Changed. A changed documentation path missing there is a coverage discrepancy. |
| unlisted, unchanged | Counts the path in `unlisted=`. | Record each unchanged documentation path as an omission discrepancy. Identify remainder-only hits supplied by the supervisor. |

## Hashes

With a merge base and a verified top, inventory the frozen range with the search pathspecs:

```text
git -C <repo_path> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true diff --raw -z --no-abbrev <merge_base> <head_sha> -- <pathspecs>
```

Use the head-side path for copies and renames. Record `none` without reading an object for
status `D` or head mode `160000`. Otherwise hash stdout from `git cat-file blob <head-side OID>`
in the frozen repository after exit 0. Inventory or blob failure stops the run with `ERROR git`.
Write `hashes.tsv` if and only if the result carries `hashes=<h>`. Count one row per inventory
entry, including `none` rows. With `hashes=off`, record that no table exists and reconcile nothing.

Compare Sol's Files rows by decoded path. Count differing literal 64-hex blob digests in
`hash-diff=`. Count missing inventory paths and rows outside the inventory in `hash-rows=`,
except that an outside row marked `excluded` is allowed. An inventoried path marked `excluded`
counts in `hash-rows=`. A deletion or gitlink requires `none`. A head blob takes `supervisor`
or a literal digest. Wrong markers count in `hash-rows=`.

## Results

`check` prints one stdout line. Lists use comma-separated IDs and `-` for the empty list.

```text
PASS searches=<n> truncated=<ids|-> unlisted=<u> hashes=<h|off> brief=<ok|skipped> index=<12 hex>
SUPPLEMENT searches=<n> match=<m> diff=<ids|-> missing=<ids|-> extra=<ids|-> not-frozen=<ids|-> malformed=<ids|pack|-> truncated=<ids|-> mentions=<k> hash-diff=<k> hash-rows=<k> unlisted=<u> hashes=<h|off> brief=<ok|skipped> index=<12 hex>
ERROR <input|out|git|rerun>: <reason, at most 160 bytes>
```

Each frozen ID has exactly one verdict among match, truncated, diff, missing, not-frozen and
malformed. The result counts matches numerically. A pack fault replaces the malformed ID list
with `pack`. PASS requires all IDs to be MATCH or TRUNCATED-OK, no extras, no pack fault and zero
mention, hash-diff and hash-rows discrepancies. Review requires `brief=ok` and carries a numeric
hash count whenever searches ran. A standalone run can pass with `brief=skipped`. Unlisted paths
can occur under PASS. Any other completed comparison yields SUPPLEMENT.

Ledger the result and full SHA-256 of `SHA256SUMS` and `hashes.tsv` when present. The first 12
hex digits of the SHA-256 of `SHA256SUMS` form `index`. ERROR lines carry no index. Record every
discrepancy, supplement, verdict ID and reported index in the assessment whatever the result.

| Result | Exit | Supervisor action |
|---|---:|---|
| `PASS` | 0 | Retain the quoted blocks, read each truncated remainder from the saved stdout and classify every mention-path row. |
| `SUPPLEMENT` | 1 | Use saved re-run output for the reported IDs, classify the mention paths and complete the comparison without another Sol run. |
| `ERROR input` or `ERROR out` | 2 | Accept no search. Correct arguments over the same files frozen at launch. `ERROR input` and `ERROR out: exists` leave nothing behind, so a retry can reuse the path if fresh. After `ERROR out: file access`, the directory exists, so use a new directory name. A frozen-file defect found after launch voids this attempt's search check. Frame a new evidence attempt with a new brief and Sol run. |
| `ERROR git` or `ERROR rerun` | 2 | Stop on the host or object fault under the existing stop rules. Accept no search under the failed check. Use a new directory name for another run. |

Preserve the pack unchanged. A `## Gaps` disclosure alone does not satisfy the search criterion.

When the re-run shows that the Sol helper of a completed explicit run skipped the commissioned searches or made up their output, log it once with
[`explicit_run.sh reject "$S" <id> --why no-work|made-up`](../../cycle-plan/reference/explicit-run.md#failure-log),
even when saved re-run output completes the comparison.
