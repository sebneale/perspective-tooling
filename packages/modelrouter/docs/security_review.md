# Review one committed change

Use `modelrouter security-review` on Linux or under WSL with Git 2.34 or
later and `modelrouter[anthropic]`. It calls the Claude API directly.
It needs neither Claude Code nor a personal sign-in. It reviews a difference
between two commits. It cannot audit the whole repository, run commands for
the model, apply fixes or prove that the code is safe.

**Before you send code**, check whether every eligible file may go to
`https://api.anthropic.com`. Both models require 30 days of retention.
An unusual key can reach the API and appear in the report. Deny sensitive
paths even if you expect the command to hide their contents. Set a workspace
spend limit in the Claude Console for a hard ceiling.

## Set up one model at a time

Copy the [tested profile and approval row](../README.md#security-review-of-one-change).
The command writes neither file.

1. In `~/.config/modelrouter/profiles.toml`, declare `anthropic/claude-fable-5-2`
   with backend `anthropic` and served name and endpoint model
   `claude-fable-5-2`. User declarations replace whole host entries, which
   replace packaged entries by name. The command loads them once. Use
   `https://api.anthropic.com` for the base URL and in `key_origins`. Only
   HTTPS on that host at port 443 with an empty path or `/` qualifies.
   Requests go to `/v1/messages`. No option can redirect them.
2. Give `key_file` the absolute path to a private UTF-8 file containing your
   organization's API key on one line. Alternatively replace that field with
   `key_env = "REVIEW_API_KEY"` and set that variable privately. Never put
   the key on the command line. The command checks origin coverage before
   reading the key. Each call needs the same valid key as at startup.
3. The required `synthetic` entry in `data_classes_allowed` grants no permission.
   In the account home's `~/.config/modelrouter/run-approvals.toml`, use
   `schema_version = 2` and one `[[approved]]` row per model. Set
   `destination` to `http/anthropic/claude-fable-5-2`, `origins` to
   `["https://api.anthropic.com"]` and `data_classes` to all declared classes
   plus `unscreened`. Record `approved_by` and `approved_on`. Keep the files
   and folder under your ownership, without links or write access for the
   group or others. New files on Ubuntu often allow the group to write, and
   the review then stops with reason `declaration` or `approval`. Run
   `chmod 700 ~/.config/modelrouter` and
   `chmod 600 ~/.config/modelrouter/*.toml` once.
   The command rereads approvals and ordinary classes before each send.
   One row must cover the destination, origin and all classes together.
4. To use `claude-opus-5-6`, repeat the profile and row with that model ID
   throughout, including in `http/anthropic/claude-opus-5-6`. Approval alone
   does not request a takeover.

The command removes five sign-in variables for its own run.
These are `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`,
`OPENAI_API_KEY` and `CODEX_API_KEY`. Using any of them as `key_env` stops
the review with reason `declaration`. The command also removes
`ANTHROPIC_BASE_URL` and `ANTHROPIC_LOG`. It sets `ANTHROPIC_OPEN_TELEMETRY` to `false`.
Unset `ANTHROPIC_CUSTOM_HEADERS`. Even an empty setting stops an attempted
call with reason `key`. The HTTP client refuses redirects and ignores
environment proxies, `SSL_CERT_FILE` and `SSL_CERT_DIR`. A declared `ca_file`
adds certificates to system trust.

Set `TMPDIR` to a folder outside the worktree on a drive that treats
uppercase and lowercase names as distinct. Under WSL, folders under
`/mnt/c` usually fail this check.

## Select the change

For example, from a worktree with an approved class called `sample`, run

```sh
modelrouter security-review --base HEAD~1 --data-class sample --deny private/ \
  --max-cost 5.50 --max-calls 12
```

Use UTF-8 and either `--name value` or `--name=value`. Only the two options
marked repeatable may occur more than once. Empty values, values starting
with `--`, unknown options and recognizable keys are refused. Model and
class names also undergo the routing checks for secret-like identifiers.

| Option | Meaning |
| --- | --- |
| `--repo` | Directory inside the worktree. Defaults to the current directory. |
| `--base` | Required first commit. |
| `--head` | Second commit. Defaults to HEAD at startup. |
| `--data-class` | Required and repeatable. Use a lowercase ASCII letter followed by up to 63 lowercase letters, digits, dots, underscores or hyphens. |
| `--deny` | Repeatable path from the repository root. Matches exactly and includes descendants, case sensitive. One trailing slash is optional. No absolute paths, empty components, `.` or `..`. |
| `--model` | Defaults to `claude-fable-5-2`. IDs must match `claude-[a-z0-9][a-z0-9_.-]{0,56}`. |
| `--takeover-model` | A distinct model ID in the same form. Allows one fresh review after explicit refusal only. |
| `--max-cost` | USD 10 by default. Use 1–9 decimal digits and optionally a dot followed by 1–6 digits. |
| `--max-calls` | 60 by default. Use 1–6 decimal digits. Even `2.0` is refused. |
| `--out-dir` | Existing absolute directory you own outside Git trees. No group or other write access. Use a private folder. |

Declare classes for **all** eligible context as well as the change. The
command adds `unscreened` because it cannot detect a missing class.
Commit IDs, branches and tags must resolve unambiguously to commits.
Use an ASCII letter or digit followed by up to 199 ASCII letters, digits,
dots, underscores, slashes or hyphens. Append any number of `~` or `^`
steps with zero to four digits each. Ranges and `..` are refused.

Use an ordinary folder with its own .git directory, a linked worktree or
a submodule with a valid link back to its worktree. Bare repositories,
a separate Git folder made with `--separate-git-dir`, a symbolic link for
.git and links in the object store are refused. Use a normal local checkout
with its own objects. For a moved worktree try `git worktree repair`.
For borrowed objects, run `git repack -a -d` while the source is available.
Verify the objects are local before removing the alternates file. Check
ownership before trusting a directory through `safe.directory`.

Staged, unstaged and untracked changes stay out. The report warns about
detected changes and incomplete checks. Filters or line endings can make
clean files look changed. With a sparse index, unstaged changes are
`unknown` if Git cannot expand the index within the check's limits.

## What can reach the reviewer

The command compares original lines and sends marked text, including mode
changes to ordinary text files. A rename can appear as a deletion and an
addition. The model can list, read and search eligible files of the second
commit. It cannot browse the working copy, follow links, write files or
request network access through these tools.

The following exclusions apply to both versions when either matches.

- `secret-name` covers `.env`, `id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`,
  `credentials`, `credentials.json` and `.netrc`. It also covers names starting
  with `.env.` or ending in `.key`, `.p12`, `.pfx` or `.pem`. `secret-folder` covers .ssh and .aws
  folders. These checks ignore case.
- `denied` covers your exclusions. `ignored` includes tracked paths matching
  Git ignore rules in either commit or local exclusions. If the command
  cannot check the rules it stops before sending.
- `bad-path` covers invalid UTF-8, more than 4,096 bytes, control characters,
  backslashes, `:$` and short Windows-like components such as `NAME~1`.
  The check ignores trailing dots and spaces in each component, so it also
  excludes `NAME~1.`. `key-in-path` means
  the path itself contains a recognized form. For a bad path the command
  checks only that additional reason.
- `same-bytes` extends exclusions to identical nonempty blobs at other
  paths in either commit. This repeats through both versions of each newly
  excluded path. An edited copy with different bytes can still go through.

A `link`, `submodule` entry or `not-text` file on either side leaves no
readable difference. Text must be UTF-8 without NUL. Each tree listing
allows 200,000 entries and 64 MiB. Eligible text has a 1 GiB scan limit,
counting both sides of changed paths and unchanged context once per path.
The reader has a separate 16 GiB total file content budget including
rereads. Exceeding either limit stops the run with `repository`. If this
happens during the scan, the message on stderr names the file where the
reader stopped. Use `--deny` to leave that file out of the next review.
No eligible change means no send.

Differences come in parts of up to 100,000 bytes. The model gets the first
and must request the rest. A `list_files` page stops at 1,000 entries or
131,072 result bytes. A read allows 2,000 lines or 131,072 result bytes.
Literal searches of hidden text accept 1–256 characters on one line and
can ignore case. They stop at 200 matches, 65,536 result bytes or 20 seconds.
The turn allows 262,144 result bytes. A tool can return `turn-budget`
before doing the work if even a minimal result cannot fit, or after the
work if the result is too large.

## Recognizable keys and near misses

Before sending, the command scans eligible head text and both sides of
eligible changes. It replaces matches with marks such as `<hidden:password>`.
Overlaps take the first kind below. A multiline match keeps its line count.
A near miss can still match another rule.

1. `api-key` matches the exact supplied value. If the last character is
   missing, this rule leaves the shortened key visible.
2. `private-key` starts at `-----BEGIN` with a label ending in `PRIVATE KEY`
   or `PRIVATE KEY BLOCK` before the closing five hyphens on that line.
   It ends at the first matching `-----END` marker, even on the opening line,
   or at end of file. This rule leaves public key blocks visible.
3. `provider-key` needs a listed prefix followed by at least 16 key
   characters. A prefix followed by only 15 characters stays visible.
   Use ASCII letters, digits, underscores or hyphens. A dot counts only
   between two such characters.
4. `jwt` needs three dot-separated parts of at least 10 ASCII letters,
   digits, underscores or hyphens each. Both of the first two start with
   `eyJ`. A token with only two parts stays visible.
5. `address-password` hides the nonempty password in a URL. After a scheme
   character and `://`, it takes the text between the first colon and the
   last `@` before a slash, whitespace or single or double quote.
   A URL with only a username has no password to hide.
6. `password` looks for a name containing one of the words below in any
   case. The rest of the name can use ASCII letters, digits, underscores,
   dots and hyphens. An optional closing quote and `=`, `:`, `:=` or `=>`
   lead to a single- or double-quoted value on the same line. Spaces and
   tabs may surround the operator. The matching quote closes after an even
   number of backslashes, including zero. The value needs at least 8
   characters and no whitespace. In the configuration files below it can
   also run unquoted to line end. Backticks do not open a value. This rule
   leaves a seven-character value visible. It also leaves a longer value
   visible if the name contains none of the listed words.

Provider prefixes and JWTs are case sensitive. Neither may directly follow
an ASCII letter, digit, underscore or hyphen. The last two rules skip
values beginning with `$`, `{`, `<` or `%`.

- Provider prefixes are `github_pat_`, `sk_live_`, `sk_test_`, `rk_live_`, `rk_test_`, `glpat-`, `xoxa-`, `xoxb-`, `xoxp-`, `xoxr-`, `xoxs-`, `AKIA`, `ASIA`, `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `AIza`, `sk-`.
- Password names contain `password`, `passwd`, `secret`, `token`, `api_key`, `apikey`, `access_key`, `private_key`.
- Configuration endings ignore case and include `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.conf`, `.properties`.

Values found in the scan with at least 8 characters also count on
repetition. API keys, provider keys and JWTs can repeat inside longer text.
Passwords must repeat as whole quoted strings or whole unquoted values in
the listed configuration files. If a file name contains a recognizable key,
the command excludes the file and hides the key in the recorded path.

File names have weaker protection than contents. A provider key or JWT
directly after a letter, digit, underscore or hyphen in a file name, such as
`backup_ghp_….txt`, does not count, and the repetition rule does not apply
to file names. The path then goes out unchanged, even if the same key is
hidden in the contents. Rename such a file before the review.

A line from a detected private key block is hidden wherever it repeats as
a whole line across the change, context and free report text, even without
an opening marker. Ignore a final carriage return and surrounding spaces
and tabs. Require at least 8 characters from `[A-Za-z0-9+/=]`, including
at least one letter and one nonletter. A line without a letter stays visible
outside the block, as do letters alone, shorter lines and embedded fragments
unless another rule matches.

Search runs after hiding. The API receives its earlier answers unchanged.
The report applies hiding to free text and paths and preserves fixed labels.
A key found only in an answer does not enter the repository's possible keys
list. **Change exposed keys.** Hiding cannot revoke them or catch every form.

## Calls and cost

Each invocation starts at zero. Both limits apply independently across
both models. Zero for either prevents sending. Equality fits. An attempt
counts once admitted, even if TLS fails or the model refuses. A refusal
discards that turn. Only a takeover authorized at startup can restart with
another model. It must pass the same checks, use the remaining budget and
receive the eligible change again. There is no automatic retry.

Each call has 900 seconds for a full turn. Partial replies do not reset
the clock. A late answer is discarded but its cost counts if the usage
arrived in time to be recorded. There is no overall time limit.

The package prices dated 2026-12-29 are in USD per million tokens.

| Model | Input | Output | Cache write | Cache read |
| --- | ---: | ---: | ---: | ---: |
| `claude-fable-5-2` | 8 | 40 | 16 | 0.20 |
| `claude-opus-5-6` | 4 | 20 | 8 | 0.20 |

Before each send, add the following amount to the cost so far. The body
includes earlier turns and tool definitions. Each call pays for the whole
conversation again. The command does not request prompt caching.

```text
((request body bytes + 1000) × input price + 32000 × output price) / 1000000
```

The allowance is 1,000 extra input tokens per call. The output maximum is
32,000 tokens. After the call, multiply the API token counts by their
respective package prices and divide the sum by a million. Refusals count
as billed. The bill can differ. There is no guaranteed input maximum.
The receipt cannot tell which credits paid.

If total reported input including cache tokens exceeds the byte estimate
plus allowance, the records flag it and show the cost even above the limit.
Missing counts make the affected totals and cost unknown. Absent cache
counts at stream start default to zero. Neither excess input nor unknown
cost permits another send. A complete final answer still counts.
If the first call ends with `call-failed` and unknown cost after an SDK
upgrade, check SDK compatibility before retrying. The service may have
charged for the call.

## Read the result

**reviewed** means the answering model received every eligible difference
and returned a readable final answer. Exclusions can remain. **not-reviewed**
appears as “not reviewed” in the report. It means the review did not finish.
Use exit 0 for automation that requires a complete review and both records.

Check the report's warnings and omissions first. Repository text is marked
as material to examine. It can still mislead the model, cause wrong or
missing findings, increase reading and cost within the limits or prevent
completion. A report without findings gives no proof of safe code.

- The remit uses OWASP Top 10 and CWE. It asks for an attack path and
  evidence, and excludes remarks without a security effect. Each finding
  gives a place, area, severity, exploit, evidence and proposed fix.
  The area can be “other”. Severity is critical, high, medium or low.
  A readable final answer must say it finished and give findings or
  explicitly say there are none. One invalid finding invalidates the answer.
  Treat model and repository text in code blocks and code spans as untrusted.
- The seven areas are logins and permissions, injection, secrets,
  encryption, file and network access, data leaks and risky dependencies.
  The model says “examined”, “not touched by the change” or “not examined”
  for each. These are its own claims. The report flags conflicts with
  findings. The command checks form and cannot verify the evidence.
- Earlier findings stand apart as unconfirmed after a complete answer or
  incomplete after a failed review. Valid findings from an early final
  answer are incomplete too. “No findings.” requires a complete review
  with no findings of either kind and no marked places in sent material.
  Possible keys show the path, commit, line and kind.
- **Not reviewed** lists known exclusions, unreadable changes, outstanding
  parts and uncertain deliveries. A changed file with no part sent to the
  last model says “not sent”. Unchanged paths held for a key appear too.
  **Context files** names the model for each file. Only supplied content
  counts. Listings alone do not. Unknown deliveries stand apart from
  confirmed ones and from the count of other unchanged files.

## Records and exits

The command attempts to write the Markdown report first and the JSON
receipt second before printing anything. They stay local. Look for
`<run_id>.report.md` and `<run_id>.receipt.json` in the accepted output
folder or under `security-reviews/YYYYMMDD` in the state folder (UTC start
date). The state folder defaults to `$XDG_STATE_HOME/modelrouter` or
`~/.local/state/modelrouter`. Override it with `MODELROUTER_STATE_DIR`.
Use private state directories (0700) outside Git. Files use 0600 and
existing records are never replaced. Avoid control characters, invalid
UTF-8 and possible keys anywhere in the output path.

If parsing fails before the command accepts `--out-dir`, even if you gave
it, records go to the state folder. A refused custom folder also falls
back there. Before the supplied key comparison succeeds, the report
withholds repository and commit details. Both JSON paths are null even
when the records exist. The stderr hint gives no actual path. Use the
run ID from stdout and the date to find the files. An unusable default
location can leave no records.

Stdout has exactly one JSON line for a handled ending. It gives
`schema_version` 1, `kind` `security-review-result`, `result`, `reasons`,
`exit_code`, `run_id`, `records` (`complete` or `incomplete`), `report` and
`receipt`. Messages, one line per call with number, model and cumulative
USD cost or `unknown`, and visible paths go to stderr after the run and
record writes. A missing file has a null path. If publication fails,
the command keeps any successful write and prints the report to stderr
if available. The review result stands.

The table gives the normal exit for each reason. A reviewed run has no
reasons. Both limits can appear together. A refusal can precede the reason
a takeover could not start. An internal error or incomplete records take
precedence with exit 1. A missing `modelrouter[anthropic]` extra gives
exit 1 before argument parsing. A reader that closes the pipe early can
cause exit 141 after the records have been written. After a closed
terminal the records are complete, but the command cannot write to the
terminal any more. Do not rely on its exit code, its JSON line or its
messages then, even if one of the outputs goes to a file. Use the records.

| Reason | Exit | Meaning |
| --- | ---: | --- |
| `argument` | 2 | Invalid or missing argument. |
| `data-class` | 2 | Missing or refused class. |
| `output-place` | 2 | Unsafe or unusable output location. |
| `repository-path` | 2 | The command cannot open the worktree or create a temporary folder outside it. |
| `commit` | 2 | Invalid, ambiguous or unresolved revision. |
| `empty-change` | 2 | No difference between commits. |
| `repository` | 3 | Git or file reading failed, or the repository exceeded a reading or scan limit. |
| `ignore-rules` | 3 | Cannot establish ignore rules. |
| `declaration` | 3 | Profile, destination or trust setup failed. |
| `nothing-eligible` | 3 | No readable eligible change. |
| `key` | 3 | A local check failed. The key is missing, unreadable or invalid. It may have changed since startup or lack coverage for the origin. Incorrect sign-in headers or a set `ANTHROPIC_CUSTOM_HEADERS` also stop the call. |
| `no-output-maximum` | 3 | The request body is invalid, names the wrong model or lacks a positive integer output limit. |
| `price` | 3 | Missing price or allowance. |
| `approval` | 3 | Required approval unavailable. |
| `call-limit` | 3 | Next call exceeds the count. |
| `cost-limit` | 3 | Next call exceeds the calculated budget. |
| `usage-missing` | 3 | Unknown cost blocks another call. |
| `call-failed` | 3 | The call or stream failed. This includes every service error, such as a rejected key (401 or 403), too little credit, a rate limit or an unknown model. The attempt counts. The report shows the service message under “Details”. |
| `timeout` | 3 | Call deadline reached. |
| `refusal` | 3 | Model refused. |
| `cut-off` | 3 | The model paused or reached the output or context limit. |
| `unreadable-answer` | 3 | Invalid turn or answer. |
| `early-answer` | 3 | Final answer before all eligible differences arrived. |
| `input-overcount` | 3 | Excess reported input without a complete review. |
| `interrupted` | 130 | SIGINT, SIGTERM or SIGHUP (closed terminal) before settlement. Later signals leave the result alone. With `nohup` the run goes on after the terminal closes. SIGQUIT, SIGKILL or a power loss leaves no records. |
| `internal` | 1 | Internal failure. |

## Receipt fields

The receipt uses UTC times, decimal strings for USD and null for unknown
counts and costs. With no attempts, calls, tokens and cost are zero.
Before key comparison, supplied limits, commit IDs, custom classes other
than `unscreened`, unpriced models and approval details can be null.
The receipt excludes file contents, requests, answers, findings, API error
text, credentials and exit code. Paths may contain marks. Backslashes are
doubled, invalid bytes use `\xNN` and controls use `\uNNNN`.

| Object | Fields | Meaning |
| --- | --- | --- |
| root | `schema_version`, `kind`, `modelrouter_version`, `run_id`, `started_at`, `finished_at`, `result`, `reasons`, `remit_version`, `change`, `models`, `takeover`, `data_classes`, `limits`, `approvals`, `ordinary`, `files_sent`, `not_reviewed`, `transmissions`, `totals` | Schema 1, kind `security-review`. Includes configured models and ending. |
| change | `base`, `head`, `head_defaulted` | Selected commits and whether HEAD was implicit. |
| takeover | `permitted`, `happened`, `after_call` | Permission and actual switch point. |
| limits | `max_cost_usd`, `max_calls`, `cost_defaulted`, `calls_defaulted`, `prices_as_of` | Applied limits, defaults and price date. |
| approvals | `present`, `sha256`, `usable`, `reason`, `source` | Last approval check, empty if none. |
| ordinary | `source`, `sha256`, `usable`, `reason` | Last ordinary class check, empty if none. |
| files_sent | `path`, `kind`, `model`, `state`, `parts_sent`, `parts_total` | Difference part numbers and total, both null for context. Delivery is confirmed or unknown per model. |
| not_reviewed | `path`, `changed`, `reasons` | Exclusions and unreadable changes, including unchanged paths held for a key. See the report for unsent parts. |
| transmissions | `seq`, `model`, `destination`, `origin`, `data_classes`, `started_at`, `call_ms`, `status_code`, `outcome`, `stop_reason`, `request_bytes`, `max_tokens`, `calculated_cost_usd`, `tokens`, `cost_usd` | Each attempt, including failures. Compare the pre-send calculation with the cost from reported usage. |
| totals | `calls`, `tokens`, `cost_usd`, `input_overcount` | Run totals and input warning. |
| tokens | `input`, `output`, `cache_creation`, `cache_read` | Counts for each attempt and for the run. |
