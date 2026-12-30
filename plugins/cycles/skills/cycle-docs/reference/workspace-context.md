# Bind a sweep to a hub or repository

This skill is independently copyable. It requires neither cycle skill nor
their agents, model pins, scratch layout or host probes. Workspace policy
supplies local facts; no development hub's paths or rules are defaults.

## Resolve only the requested scope

1. Use `root=<absolute git root>`, with `hub=` accepted as a compatibility
   alias, or the current session's Git root. `instructions=` is retired
   (D-CSC-5, 2026-09-18): stop if supplied. If both root arguments are supplied,
   they must resolve to the same root. Read that root's README and applicable
   AGENTS/CLAUDE instructions. Follow applicable ancestor rules, but do not
   search parent or sibling repositories to choose a different workspace.
2. Resolve an explicit `profile=<path>` relative to that root. Otherwise use
   its `.claude/cycle/HUB.md` when present; without one, derive the bindings
   below from local policy and the requested scope. An explicitly selected
   missing profile or a missing referenced policy is a setup gap, never
   permission to borrow another workspace's profile. Continue independent
   read-only inspection and hold only actions needing the missing binding.
3. A hub-wide sweep uses the local manifest's documented checkout-resolution
   rule or an explicit inventory. A standalone repo needs only its own root;
   no manifest is required. Do not guess that every subdirectory is a member
   repo, or that nested repositories share policy. Resolve actual Git roots
   and preserve narrower user scope. If a requested full hub inventory is
   unknown, report that coverage gap instead of claiming a full sweep.
4. Read the profile's **Documentation policy** link or inline documentation
   bindings. Resolve profile paths against the selected root, policy-link
   paths as that policy declares, and repo-relative destinations against
   their owning repo. Skill references resolve from this installed skill
   directory, independently of the target root. Record resolved scope,
   policy sources and checks in the working notes or sweep audit.

## Documentation bindings

Use these fields in an existing local policy or a dedicated Markdown profile.
Only resolve what the selected mode needs. State `none` for an absent checker,
tracker or shared summary; absence does not require inventing one. Do not
source or evaluate Markdown as shell code.

| Field | Supplied by the workspace |
|---|---|
| Workspace kind and repository inventory | Hub/member resolution rule, or standalone repo root |
| Documentation policy | Inline rules or an explicit local policy path |
| Evidence and current summaries | Primary sources, current-state sections and dependent entry points |
| Checks | Exact command, working directory, runtime and coverage; distinguish fast, focused and full-sweep gates, or explicit absence |
| Ownership and lifecycle | Document destinations, status fields, frozen sections, allowed amendments, archive/index policy and path-resolution conventions |
| Work records | Canonical issue/task/coordination destinations and schemas, or explicit absence |
| Sweep record | Owning audit directory and naming convention, or report in the response when no stored record is required |
| Authority and exceptions | Reserved actions, conditional host/data rules, known intentional divergences and evidence sources |

A configured required check that is missing or fails is a blocker for that
gate, not equivalent to having no checker. Manual inspection cannot be called
a passing automated check. Without a prescribed suite, use relevant existing
documentation/link checks and direct evidence; report actual coverage and gaps.
Never run another workspace's build or check commands by analogy.

## Migration

Copy the complete `cycle-docs/` folder to the target's skill installation.
Bind it to the target's existing rules, or add a profile with the fields above
at the optional default path or an explicit `profile=` path. When installed
with the cycle pair, their local profile can link the documentation policy;
cycle-docs reads only the relevant bindings. It does not inherit cycle model,
approval or sandbox preflights. Test a focused read-only check against the
target's actual documents before commissioning a broader sweep.
