# Evidence pack brief — cycle-review

The supervisor fills every placeholder in a frozen copy (`$S/evidence_brief.md`)
and launches one batch: Sol `medium` (`helper-read`, read-only, via
`explicit_run.sh launch … --wait foreground`, per codex-invocation.md) or, when Codex is unavailable, the Haiku `evidence-collector`
agent. The batch collects and structures; it never judges acceptance, runs
tests, edits files or posts to the forge. Read only the listed scope; the
protected-data exclusions bind even to tracked files.

- Lane: {{LANE}} — `Sol` (the Codex helper, with a read-only shell) or `collector` (the Haiku evidence-collector agent); a rule marked for one lane does not bind the other
  For the collector lane, the supervisor states beside the Lane value the
  harness version, entrypoint and delivery form it will launch with and, as
  evidence reference, the latest recorded offered-set observation for that
  surface (for example, an execution record's `prompt_snapshot.tools` row),
  writing `unknown` for any value it does not know.
- PR: {{PR_URL}} — head {{HEAD_SHA}}, base {{BASE_REF}} @ {{BASE_SHA}}, merge base {{MERGE_BASE}}
- Local objects: {{REPO_PATH}} (fetched; for Sol use
  `git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true show` or
  `git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true diff {{MERGE_BASE}}...{{HEAD_SHA}}`;
  for the collector use `git show`/`git diff {{MERGE_BASE}}...{{HEAD_SHA}}`)
- Checkout at HEAD_SHA: {{HEAD_CHECKOUT}} — an absolute path whose `git rev-parse HEAD` the supervisor has checked equals HEAD_SHA, whose `git status --porcelain` is empty and whose `git rev-parse --show-toplevel` prints the path's resolved (`realpath`) form, so that it is the top of a working tree; otherwise `none`, and no clean root is then named
  If a candidate path for this field fails any of the HEAD, clean-status
  or tree-top checks, keep HEAD_CHECKOUT as `none` and name no clean root.
  No mention search runs. The supervisor fills `Exact command(s)`
  with `none — searched path not a tree top` when the tree-top check
  failed, and otherwise with `none — candidate checkout not verified`.
  Sol records under `## Gaps` that no mention search ran, with that reason.
  For the collector lane, both values remain `n/a — collector lane`.
  When `HEAD_CHECKOUT` is `none` because no candidate checkout was offered,
  the whole-tree mention search still runs object-based through `REPO_PATH`
  at `HEAD_SHA`; only a failed candidate stops it.
  This applies to the Sol lane; the collector lane's values remain
  `n/a — collector lane`.
- Purpose and acceptance criteria: {{CRITERIA_LIST}}
- Forge read commands or cached responses: {{FORGE_READ_PATHS}}
- Allowed read paths / exclusions: {{READ_SCOPE_AND_DENYLIST}}
  Give the frozen `READ_POLICY` file's absolute path and SHA-256 beside
  the inlined Appendix-B rows.
  For the collector lane, each root the supervisor names as containing no
  excluded path lies inside the allowed read paths and inside the
  `Checkout at HEAD_SHA` directory, and is written relative to that
  directory. Before checking links or listing, the supervisor checks the
  root itself, as a path relative to the checkout, against every exclusion
  in the brief's read scope and every denylist row this brief inlines.
  A root that is, or lies inside, an exclusion is never named. Before
  matching, the supervisor expands `~` and any home-directory or
  environment-variable shorthand in a read-scope exclusion to an absolute
  path; if its absolute form cannot be determined, no root is named.
  Treat the expanded path like any other exclusion starting with `/`.
  Only denylist rows inlined from Appendix B and exclusions marked in the
  brief explicitly as repository-anchored keep the repository-root reading of a
  leading `/`: `/logs/` means the checkout's top-level `logs/`.
  An inlined Appendix-B row is a path that appears, as written, as a row of a
  table in the brief's frozen read-policy (`READ_POLICY`) file.
  The brief gives that file's absolute path and SHA-256 beside the inlined
  rows. Without that path and hash, no exclusion counts as an inlined
  Appendix-B row: match every leading-`/` exclusion absolutely as well as
  from the repository root.
  Every other exclusion is a read-scope exclusion, including every `~`,
  home-directory or other absolute path listed beside the rows or in the same
  policy text.
  Every other read-scope exclusion starting with `/` is matched both as an
  absolute filesystem path and from the checkout root; a match either way
  rejects the root. No marker is needed for absolute matching. Use both the
  checkout's lexical absolute path and its fully resolved path (as
  `realpath` gives it). Form the absolute paths of the root and each listed
  entry by appending its checkout-relative path to each checkout path.
  Match each absolute exclusion both as written (after shorthand expansion)
  and in its fully resolved form (as `realpath` gives it, where the path
  exists) against both absolute forms of the root and each listed entry;
  any pairing that matches rejects the root. This is sound because no
  component below the checkout may be a symbolic link, as checked below.
  Exclusions without a leading `/` match at any depth, so `.env.*` matches
  `docs/.env.local`.
  Next, the supervisor checks the root and each of its path components
  below the checkout; if any is a symbolic link, the root is not named.
  It then lists every entry under the root in that checkout, with its type,
  including hidden and ignored entries, without opening contents, and
  checks each entry against every exclusion and inlined denylist row using
  the same path-matching rules. The listing does not follow symbolic
  links and does not descend into an entry that matches. If any entry
  matches or is a symbolic link, the root is not named. The brief records
  the listing command and the result of that check beside each named root.
  Otherwise, including when `Checkout at HEAD_SHA` is `none`, state that
  there are none.
- Sol mention search:
  - Exclusion pathspecs: {{SOL_EXCLUSION_PATHSPECS}}
  - Exact command(s):
    {{SOL_MENTION_SEARCH_COMMANDS}}
- Output: {{OUTPUT_PATH}} — Sol writes through its explicit-run output file (`--out`); the Haiku `evidence-collector` returns the pack as its hand-back message (`SubagentHandback`) when the harness offers that tool, and otherwise as its final response, in both cases the pack and nothing else, and the supervisor saves its `SubagentHandback` message text byte-for-byte here; only when no hand-back exists does it save the last assistant text byte-for-byte, recording that fallback. It then computes the sha256 and ledgers it before use.

For Sol, before freezing the brief, write and freeze `$S/evidence_searches.json` and ledger its
SHA-256. Use the [version 1 fields](evidence-check.md) with `purpose` set to `review`. Copy the
brief's `head` and `merge base` into `head_sha` and `merge_base`. Set `repo_path` to the absolute
`Local objects:` path, except for the REPO_PATH exclusion below. The supervisor owns the
completeness of `pathspecs`. Start with `.`, then include one pathspec string (without shell quotes)
`:(exclude)<dir>/` or `:(exclude,glob)<glob>` for every exclusion
in the brief's read scope and protected-data denylist, including untouched
exclusions, using the clean-root paragraph's path-matching rules. That
paragraph's definition of an inlined Appendix-B row and its path-matching
rules bind this field notwithstanding its collector-lane marking. A denylist row
written with a leading `/` is anchored at the repository root, is inside
the repository, and takes a pathspec without that slash: `/logs/` becomes
`:(exclude)logs/`. A row starting `**/` takes the glob form:
`**/<x>/` becomes `:(exclude,glob)**/<x>/**`. A read-scope exclusion starting
with `/` (including after shorthand expansion such as `~`) that is neither
an inlined Appendix-B row (as defined above) nor explicitly repository-anchored
also takes a repository pathspec without its leading slash: it is excluded
from the checkout root too, while the read policy still binds its absolute form.
The named checkout paths are REPO_PATH's working-tree top (when REPO_PATH is
not a bare repository) and HEAD_CHECKOUT when it is not `none`, each taken in
its lexical absolute form and its resolved (`realpath`) form. An exclusion
starting with `/` after expansion whose written or resolved form lies inside
any named checkout path also takes a pathspec for its path relative to that
checkout path. Both paths hold the same tree at HEAD_SHA, so the pathspec
applies to the search through REPO_PATH. For example, with REPO_PATH
`/srv/repo` and HEAD_CHECKOUT `/srv/wt`, `/srv/wt/data/` also takes
`:(exclude)data/`. An absolute path takes no checkout-relative pathspec
only when neither its written nor its resolved form lies inside any named
checkout path; the read policy still binds its absolute forms.
Express a read scope narrower than the repository as further exclusions in `pathspecs`.
List every name withheld by the match in tier-procedures.md, including rename
and copy destinations, as an exclusion in this brief's READ_SCOPE_AND_DENYLIST.
For each name add `:(exclude,glob)<path>` to `pathspecs`, escaping each `\`,
`*`, `?`, `[` and `]` in the repository-relative path with a backslash.
In `searches`, freeze one entry per changed-symbol pattern in command order. Use fixed mode
for a symbol beginning with `-` or containing regex metacharacters, otherwise regex mode.
With searches, set `no_search_reason` to `null`. For every no-search fill, set `searches` to `[]`:

- If REPO_PATH in its written or resolved form equals or lies inside an exclusion, set
  `repo_path` to `null` and `no_search_reason` to `searched path excluded`. Both rendered
  values are `none — searched path excluded`.
- If only HEAD_CHECKOUT meets that condition, keep the non-null `repo_path` and use the same
  reason. The rendered pathspec value keeps the Q-quoted list. In either exclusion case, Sol
  records the reason under `## Gaps`.
- For the tree-top and checkout stops below, keep the non-null `repo_path` and use
  `searched path not a tree top` or `candidate checkout not verified` as applicable.
  With no changed-symbol pattern, keep the non-null path and use `no changed symbol`.

Run `"$REVIEW_REF/evidence_check.sh" render "$S/evidence_searches.json"` and paste its output
unedited into the two values. Put line 1 after `Exclusion pathspecs: `. With searches, leave
nothing after `Exact command(s):` and indent each following rendered `M<k>` line four spaces.
With zero searches, put line 2 (`none — <reason>`) one space after that colon. Remove the
placeholder and leave nothing else before the next field. The renderer uses this command form:

```text
git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true grep -l <P> <HEAD_SHA> -- <Q(pathspec 1)> <Q(pathspec 2)> …
<P>    = Q(pattern)            regex mode
       = -F -e Q(pattern)      fixed mode
Q(s)   = ' + s with each ' replaced by '\'' + '          always single-quoted
<repo> = REPO_PATH bare when it matches ^[A-Za-z0-9_@%+=:,./-]+$, otherwise Q(REPO_PATH)
```

After freezing the brief, require the following command to print `BRIEF ok` before launching Sol:

```bash
"$REVIEW_REF/evidence_check.sh" render "$S/evidence_searches.json" --brief "$S/evidence_brief.md"
```

For a correction before launch, freeze the corrected JSON or brief under a new name, ledger its
SHA-256 and repeat the comparison with the new name. For the collector lane, fill both values
with `n/a — collector lane`, with no continuation line, no search JSON and no `check`.

REPO_PATH is the brief's absolute Local-objects path, the top of a working
tree or a bare repository. HEAD_CHECKOUT, when it is not `none`, is the top
of a working tree. Neither is ever a subdirectory of a working tree, because
the pathspecs are written relative to the repository's top-level tree.
The supervisor confirms that `git -C <path> rev-parse --show-toplevel` prints
the path's resolved (`realpath`) form for HEAD_CHECKOUT when it is not
`none`, and for REPO_PATH unless
`git -C <REPO_PATH> rev-parse --is-bare-repository` prints `true` and
`git -C <REPO_PATH> rev-parse --absolute-git-dir` prints the `realpath` form
of REPO_PATH.
A subdirectory of a working tree and a repository's `.git` directory both
fail this check. If either check fails, no mention search runs: the
supervisor fills `Exact command(s)` with
`none — searched path not a tree top`, and Sol records under `## Gaps` that
no mention search ran, with that reason.
This stop also applies when a candidate path for `Checkout at HEAD_SHA`
failed any of the HEAD, clean-status or tree-top checks: keep HEAD_CHECKOUT
as `none`, name no clean root and run no mention search. The supervisor fills
`Exact command(s)` with `none — searched path not a tree top`
when the tree-top check failed, and otherwise with
`none — candidate checkout not verified`. Sol records under `## Gaps` that
no mention search ran, with that reason.
For the collector lane, both values remain `n/a — collector lane`.
In the canonical rendering above, `<HEAD_SHA>` is the PR head and the
pathspecs are `'.'` followed by every exclusion pathspec. `git -C` is needed
because the Sol run's working directory (`--workdir`) is the hub, which need not
hold HEAD_SHA. This field binds only Sol; for the collector lane the
supervisor fills both values with `n/a — collector lane`. The collector's
command list is unchanged and still never uses `-C`.

For the collector lane only (this command list does not bind the Sol lane),
run only plain `git show`, `git diff`, `git log`, `git merge-base`,
`git merge-tree` and `sha256sum <file>` from the session working directory,
with no git option before the command word (no `-C`, `-c`, `--git-dir` or
`--work-tree`), no
`--output` option in any spelling or quoting
(the bundle's collector-guard hook enforces this list where it is attached;
the list binds you whether or not it is), no redirection, no command
chaining and no pipe other than the head-blob pipe
below. When the brief's REPO_PATH value is not that working directory,
the git objects are unreachable: record each git-derived section under
`## Gaps` with that reason instead of guessing; the supervisor then uses the
Sol lane or its own reads.
`sha256sum <file>` takes one path relative to the session working directory,
with no leading `/` or `~` and no `..` component (`:` and `)` also separate
components); the guard, where attached, refuses such a path as R6a and a quoted
command word, a missing or extra operand or an option as R4; other defects keep
their own rules.
A path's head-blob hash is the output of
`git show <HEAD_SHA>:<path> | sha256sum` run from the session working directory,
the only permitted pipe; never report a working-tree `sha256sum <file>` result
as a head-blob hash; a path deleted in the range or otherwise absent at HEAD_SHA
has no head-blob hash — report that absence under `## Gaps`.
A path inside the brief's exclusions or protected-data denylist is never
content-read through git either: its content must not appear in any command
output. Do not `git show` it, and do not run `git show <commit>`, `git log -p`
or a content `git diff` over a range that touches it unless a pathspec exclusion
such as `':(exclude)<path>'` removes it; `git merge-tree` takes no pathspec, so
do not run it on such a range. Use name/stat forms such as
`--name-status`/`--numstat` instead; list its status and path only, and put its
head-blob hash under `## Gaps` as excluded.

Sol writes the pack to `{{OUTPUT_PATH}}` through its explicit-run output file (`--out`).
The Haiku `evidence-collector` writes no file: it returns the complete pack as
its hand-back message (`SubagentHandback`) when the harness offers that tool,
and otherwise as its final response; in both cases, the pack and nothing else
(no preamble, output path or hash outside
the pack). The supervisor saves the collector's `SubagentHandback` message text
byte-for-byte to `{{OUTPUT_PATH}}`; only when no hand-back exists does it save
the last assistant text byte-for-byte, recording that fallback. It then computes
the sha256 and ledgers it before using the pack. In either lane, use exactly these
sections, in order, each bounded as stated:

```text
## Criteria map       — C<k>: criterion → path:line anchors that bear on it, or `no anchor found`
## Commits            — sha, author, subject (all commits base..head)
## Files              — status, path, +/- lines, head-blob hash (Sol marker below; all files)
## Symbols            — changed functions/classes/config keys per file (≤ 3 lines per file)
## Docs touched       — documentation/tracker paths changed, and documentation paths that mention changed symbols but were not changed
## Checks             — required remote contexts with state and URL; native approvals with identity/date/staleness; draft flag; base freshness (commits on base absent from head)
## Linked             — PRs/issues referenced in the description or commits
## Gaps               — anything requested above that could not be read, with the reason
```

Facts only, each traceable to a path, SHA or API response. No recommendations,
severities or verdicts. Do not summarise diffs in prose beyond `## Symbols`.
Missing evidence is listed under `## Gaps`, never guessed.

For Sol only, use one `## Files` row per file:
`- <status> <added> <deleted> <hash> <path>`. Use the `--name-status` code
and the `--numstat` counts (`-` for binary counts). The path follows the
four space-separated fields and extends to the end of the line; use the
head-side path for renames and copies. Use `excluded` for a path inside the
exclusions, `none` for status `D` or a head-side gitlink (mode `160000`),
and `supervisor` for a head blob. Sol does not compute hashes.
Reconcile Sol's rows by C-unquoted head-side path against the checker's authoritative
`hashes.tsv`. The result counts differing literal digests in `hash-diff=` and missing or
inconsistent rows in `hash-rows=` under the [hash rules](evidence-check.md#hashes).
A gitlink marked `supervisor` counts in `hash-rows=` and is recorded as a discrepancy rather than
a Sol pack failure because Sol's `--name-status` and `--numstat` do not show the mode.
A rename into an excluded head-side path leaves the old path as an unmatched inventory `D` row.
It counts in `hash-rows=` and is recorded as a discrepancy, not a Sol pack failure.
Record every discrepancy in the assessment whatever the result line says. With `hashes=off`,
record that no hash table exists and reconcile nothing. An inventory or blob failure yields
`ERROR git`. Stop and accept no search under the failed check.

For Sol `## Docs touched`, use `### Changed`, the ordered `### M<k>` blocks, then `### Mentions`.

| Rule | Required form |
|---|---|
| G1 | Start at the single `## Docs touched` heading, optionally followed by a space and text. End at the next line starting `## ` outside a fence. A missing or repeated heading makes the pack `MALFORMED`. |
| G2 | `### Changed` contains one `- <path>` per changed documentation or tracker path, or `- none`. |
| G3 | Include one `### M<k>` block per frozen command, in label order, each label once. |
| G4 | Include `command: <text>`, `exit: <integer>` and `output: <form>` in that order, each once. `<text>` is the command as run, with no surrounding backticks, quotes or label. Strip trailing spaces, tabs and CR from header lines only. |
| G5 | Allowed output forms are `complete`, `empty`, `first <q> of <n>`, `first <q> of unknown` and `error`. |
| G6 | `complete` and both `first` forms take an immediate fence using exactly `~~~~` on its own line at each end. `empty` and `error` have no fence. |
| G7 | Every fenced line is one output line copied byte for byte in returned order. Every line begins `<HEAD_SHA>:`. A blank or other line makes the block `MALFORMED`. |
| G8 | `empty` means `git grep -l` printed nothing and exited 1. An error status uses `error`, with its error text under `## Gaps`. Exit 0 is the normal match result. |
| G9 | Use `first <q> of <n>` when Sol saw all `<n>` lines, `<n>` is greater than 200 and `<q>` is 200. Use `first <q> of unknown` when the exec result was cut short, quoting only its unbroken leading `<q>` lines. Both forms require a `## Gaps` line of the form `- M<k>: <text>`; without it the block is `MALFORMED`. |
| G10 | `### Mentions` follows the blocks and takes exactly one of three forms. (i) One `- M<k>[,M<j>…]: <path>` line per unchanged documentation path shown in the cited blocks; `<path>` is the full output remainder after `<HEAD_SHA>:` and extends to the end of the line. (ii) Exactly one `- none` line when frozen searches exist and the blocks show no unchanged documentation path. (iii) The G12 line. A sentinel never appears with citation lines or with the other sentinel. |
| G11 | Ignore blank lines outside fences. In `### Changed` and `### Mentions`, lines without the `- ` prefix are notes. Inside an `M` block only the specified lines are allowed. |
| G12 | When the brief has no `M` lines, omit the `M` blocks and use exactly one `### Mentions` line, `- none — no mention search ran: <reason>`, where `<reason>` is the brief’s reason after `none — `, byte for byte. |

In fences, `### Changed`, `### Mentions` and `## Files`, keep each path in
Git's printed ASCII form. Git C-quotes it inside double quotes for a byte
outside printable ASCII, a double quote, a backslash, a tab or a newline;
otherwise the path is raw. Fenced output stays byte-exact. Compare path
identity by C-unquoting values that begin with a double quote
(`\a \b \t \n \v \f \r \" \\` and three-digit octal escapes); take other
values as raw bytes.

```text
## Docs touched
### Changed
- docs/status.md
### M1
command: git -C /srv/repo --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true grep -l 'parse_config' 0123456789abcdef0123456789abcdef01234567 -- '.' ':(exclude)data/'
exit: 0
output: complete
~~~~
0123456789abcdef0123456789abcdef01234567:README.md
0123456789abcdef0123456789abcdef01234567:docs/we`ird name.md
~~~~
### M2
command: git -C /srv/repo --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true grep -l -F -e '1.13.2' 0123456789abcdef0123456789abcdef01234567 -- '.' ':(exclude)data/'
exit: 1
output: empty
### Mentions
- M1: README.md
- M1: docs/we`ird name.md
```

For example, if M1 returns all 205 lines, use `exit: 0` and
`output: first 200 of 205`. Between the two `~~~~` lines copy exactly the
first 200 returned lines. Under `## Gaps` include
`- M1: 5 of 205 output lines omitted.`

A file read or search (Read, Glob, Grep, or in the Sol lane a shell read such
as `cat` or `rg`) sees the checkout that holds the file, not HEAD_SHA. Use one
for a `path:line` anchor or a mention search only inside the checkout that the
brief's `Checkout at HEAD_SHA` field names, and never on a path inside the
exclusions; when that field is `none`, use none.

For the Sol lane only: shell name listing (`ls`, `find`, `tree`,
`rg --files`, shell glob expansion and equivalents) counts as touching the
paths it lists. Never list an excluded root or descend into an excluded
directory. List without filters only under a root the brief names as
established under the clean-root paragraph above, with its recorded listing
command and result. That paragraph governs this root despite its
collector-lane marking. Any other listing must exclude every exclusion pattern,
file patterns included, and prune every excluded directory before descent.
When safe coverage cannot be established, record the gap under `## Gaps`
rather than listing.

For the collector lane only: Glob name listing counts as touching a path.
Each brief-named root resolves against the `Checkout at HEAD_SHA` path, never
the session working directory.
Run Glob only under a root the brief names as containing no excluded path,
including the denylist's anywhere-pattern rows. Grep's `path` must be such a
brief-named root or a path inside one; only then does it count as matching no
excluded path. A `glob` only narrows the search within that path and never
stands in for it. Otherwise do not search it and record the gap under
`## Gaps`. Grep discovery lists only matching files, omits empty files and may
omit binary files. When that cannot provide the requested coverage safely,
record it under `## Gaps`.

The observed collector launch used Claude Code 2.1.296, `sdk-cli` (headless
`claude -p`), with `--plugin-dir`: its `prompt_snapshot.tools` offered Read
and Bash only, not the declared Glob and Grep. The interactive entrypoint
and other versions under plugin delivery were unobserved; whether entrypoint,
version or delivery form caused the narrower set is unresolved. Availability
is shown by the offered set, not by calls. In the collector lane, if a mention
search, Glob listing or Grep-derived `path:line` anchor needs an unoffered
tool, do not substitute another command, `git grep` or tool. Record each
affected request under `## Gaps` with the tool-not-offered reason and copy
the harness version, entrypoint, delivery form and offered-set evidence
reference from the brief.

For every Sol Git command, including patch reads, use
`git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true`
before the subcommand, with `<repo>` rendered as above. A git command that reads
HEAD_SHA's objects sees HEAD_SHA itself. Follow the earlier definition of
`pathspecs` for directory and glob forms. Cover every exclusion in the brief's
read scope and protected-data denylist, never only the excluded files the range touches.
Take every other line number only from git output for
HEAD_SHA that prints it: an `@@` header of the range's diff hunks, counting
lines within that hunk, or, in separate Sol execs,
`git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true grep -n <pattern> <HEAD_SHA> -- <pathspecs>`
with the exclusion pathspecs, or
`git -C <repo> --no-literal-pathspecs --no-lazy-fetch --no-replace-objects -c core.quotePath=true show <HEAD_SHA>:<path> | rg -n <pattern>` for a path outside the exclusions. The
collector lane must not run `git grep`, even where the harness allows it. In
the collector lane, `git show <HEAD_SHA>:<path>` output carries no line
numbers, so an anchor taken from it is path-only, with no line. A mention
search covers every documentation path at HEAD_SHA outside the exclusions, not
only the changed files: in the Sol lane, run the brief's frozen
`Exact command(s)` verbatim over the whole tree at HEAD_SHA with every
listed pathspec, then identify documentation paths from those results.

- **N1** Run each frozen command `M<k>` in its own exec, in order: the exec carries that one line exactly as the brief gives it, without its label, and nothing else.
- **N2** Never chain or wrap it: no `&&`, `||`, `;`, `&`, newline, pipe the frozen line does not contain, redirection, loop, subshell, command substitution, variable, `xargs`, `head` or `tail`; never add, drop or reorder an option, quote or pathspec.
- **N3** Write one block per frozen command under `## Docs touched`, in the brief's block form: label, command as run, exit status, output.
- **N4** Copy each output line from that command's exec result exactly as the tool returned it; never retype, reorder, summarise or reconstruct it.
- **N5** If the output is longer than 200 lines, quote the first 200, mark the block `output: first 200 of <n>` and record the omission under `## Gaps`.
- **N6** If the exec result is cut short or marked truncated, do not run the command in any other form: quote only its unbroken leading lines, mark the block `output: first <q> of unknown` and record it under `## Gaps`.
- **N7** Output from an exec that ran more than one command belongs to no block; run that frozen command again alone.

No changed-file-only or single-blob restriction substitutes for the whole-tree
search.
In the collector lane, Grep within the named checkout with its `path` set to
a root the brief names as containing no excluded path, including the
denylist's anywhere-pattern rows, or a path inside one; only then does it
count as matching no excluded path. A `glob` only narrows the search within
that path and never stands in for it. Otherwise do not search it. Record each
line number or mention search that cannot be derived that way, including a
search over fewer paths, under `## Gaps` with that reason.
