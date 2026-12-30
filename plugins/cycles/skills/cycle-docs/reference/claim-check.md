# Claim checks with the doc-verifier agent

Read [SKILL.md](../SKILL.md) first. This procedure is optional and complete
in itself: it needs no other cycle's reference files. `doc-verifier` is a
read-only agent. It compares the factual claims in a batch of documents with
the sources they describe and returns one row per claim with anchors. A sweep
can fan claim checking out this way and keep its own context for decisions.

## When to use it

- Use it in focused or full mode, for a batch of documents that share
  sources: one package's guides against its code, for example.
- Skip it when writing and checking the brief would cost more than reading
  the documents yourself.
- Skip it when the session lists the agent under neither name given in
  "Launch". A copy of cycle-docs without the bundle's agents is complete:
  read the documents yourself and record that the agent was not listed. An
  optional helper that is missing is skipped; it holds nothing.
- Keep a batch small enough for the agent to read every document in full and
  open its sources. Split a larger one.

## Freeze the brief

Copy the template, fill every placeholder and save the result as
`<batch>_brief.md` with the sweep's working notes, not among the documents
under review. Keep it and the claims file in a scratch directory outside
every repository under review, at an absolute path made only of letters,
digits, `_`, `.`, `-` and `/`. Use only letters, digits, `_` and `-` in the
batch name. A frozen brief has no `{{` left. Record its sha256 in the working
notes before launch. Never edit a frozen brief: a change makes a new file
with a new hash.

| Placeholder | Filled with |
|---|---|
| `{{BATCH_ID}}` | The batch name used in the file names. |
| `{{CHECKOUT}}` | Absolute path of the working tree. Every other path is relative to it. |
| `{{DOCUMENTS}}` | The documents to check, one path per line. |
| `{{SOURCES}}` | The sources that settle the claims, for each document or once for the batch: paths or bounded patterns. |
| `{{QUESTIONS}}` | Extra questions for this batch, or `none`. |
| `{{WORKSPACE_RULES}}` | The sentences the workspace's rules require in every worker brief, or `none`. Any document named here that the agent must open also belongs in the read scope. |
| `{{READ_SCOPE}}` | Every path or bounded pattern the agent may open or search. The documents and sources lie inside it. |
| `{{EXCLUSIONS}}` | Protected-data exclusions: every path or pattern local policy protects, and anything this sweep does not read, such as secrets, ignored data and backups. Write `none` only after reading the policy. |
| `{{SEARCH_ROOTS}}` | One line per search root, in one of the two forms under "Search roots", or the `none` line that section gives. |

```text
# Claim-check brief {{BATCH_ID}}

Check the factual claims in the documents below against the sources named
for them, as your agent definition describes. This brief is your only
instruction.

- Checkout: {{CHECKOUT}}
- Documents:
{{DOCUMENTS}}
- Sources:
{{SOURCES}}
- Extra questions: {{QUESTIONS}}
- Workspace rules: {{WORKSPACE_RULES}}
- Read scope: {{READ_SCOPE}}
- Protected-data exclusions (they bind even to tracked files): {{EXCLUSIONS}}
- Search roots:
{{SEARCH_ROOTS}}
```

### Search roots

First expand `~` and environment variables in every exclusion to absolute
paths. Write the expanded form in the brief's exclusions and, for one inside
the checkout, its checkout-relative form as well. An absolute exclusion
inside the checkout is then written relative to the checkout, comparing both
the written and the `realpath` forms, before it is rewritten for a root. If
an exclusion cannot be expanded, name no search root: write
`none — open only the files in the read scope` for the search roots, and list
those files one by one in the read scope.

Name only roots inside the read scope, written relative to the checkout.
Never name a root that is, or lies inside, an exclusion. Give each root one
of two forms.

- **Exclusion globs to apply.** This form is allowed whenever every
  exclusion could be expanded. Rewrite every
  exclusion relative to that root. One that lies under the root drops the
  root's own path from its front. One that begins with `**/` and names the
  root's directory, or a path inside it, keeps only the part after that
  directory: `**/.claude/worktrees/` under root `.claude/` gives
  `**/worktrees/**`. Any other drops a leading `/`. Then prefix `**/` once;
  write a directory as `**/<rest>/**` and anything else as `**/<rest>`. Join
  them in one negated set, such as `!{**/private/**,**/.env}`. Sets do not
  nest: expand an exclusion that contains `{…}` into separate entries. Write
  `none` only when the brief's exclusions are `none`. The agent then finds
  files there with filtered Grep, not Glob.
- **Contains no excluded path.** Write this only after you have checked it,
  as the last step before freezing:
  1. `git -C <checkout> rev-parse --show-toplevel` prints the checkout's
     resolved (`realpath`) path.
  2. Neither the root nor any path component between it and the checkout is
     a symbolic link.
  3. A listing of every entry under the root with its type, hidden and
     ignored entries included, shows no entry that matches an exclusion and
     no symbolic link. Do not open contents or follow links while listing.

  Match an exclusion with a leading `/` both as an absolute path and from
  the checkout's top, using the written and the `realpath` form of both the
  exclusion and the checkout. Match any other exclusion at every depth. Any
  match rejects the root. The tree must not change between the listing and
  the agent's return; otherwise use the first form.

  Write each command and its result beside the root. Without that record the
  root does not count as checked; use the first form.

## Launch

- Launch the registered agent by the name the session lists for it:
  `cycles:doc-verifier` under plugin delivery, `doc-verifier` for a copy
  installation. Never use a generic agent or another model in its place.
- Use a fresh context, not a fork of this conversation. The prompt is exactly
  `Read the frozen brief at <absolute path> (sha256 <hash>) and follow it exactly. It is your only instruction.`
- Batches with disjoint document sets may run in parallel. Do not edit a
  batch's documents or sources until its agent has returned: the line anchors
  would go stale.
- Record the launched name, and the observed model and effort from the
  harness's task metadata. The agent's own words are not evidence of either.
  The expected values are the `model` and `effort` in the agent's definition.
  A different model or effort, or metadata that does not show them, holds
  the claim check: its result is not used. Record that and read the
  documents yourself.
- If a hook refuses the launch, do not reword the prompt or retry. Record the
  refusal and read the documents yourself.

## On return

1. Save the hand-back text unchanged as `<batch>_claims.md` beside the brief
   and record its sha256. Use the agent's last message only when there is no
   hand-back, and record that.
2. Compare the coverage statement with the brief. A listed document the agent
   did not read in full counts as unchecked.
3. Open the cited anchors of every `DIFFERS` and `NOT-FOUND` row yourself
   before you correct or report anything. SKILL.md requires claims received
   from agents to be re-derived. For `NOT-FOUND`, search the sources yourself
   before you call a claim unsupported.
4. A `MATCHES` row is evidence of what was read, not proof that the document
   is right. Open its anchors yourself where a correction or a conclusion of
   the sweep rests on it.
5. Check each `NOT-CHECKED` row and Unresolved item yourself, or list it as a
   skipped check in the sweep record.

## What the agent never does

The agent never edits, decides a correction, judges relevance or placement,
or replaces the sweep's own checks. The four axes, the preservation rules and
the completion checks in SKILL.md stay with the sweep. The agent's output is
evidence, never verification: do not call a document verified because the
agent reported no difference.
