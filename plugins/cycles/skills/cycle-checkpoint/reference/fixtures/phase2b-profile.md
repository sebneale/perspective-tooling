# LAB cycle hub profile

This is LAB's binding policy for the reusable cycle and doc-sweep skills. Paths below are
relative to the selected LAB hub root unless absolute. The profile preserves
existing LAB authority, containment and output routing; it is not a template
for another hub.

| Field | Value |
|---|---|
| Workspace kind | hub |
| Approver | Seb |
| Repository inventory | `repos.yml`: hub ID `hub`, then every key under `repos`, checkout `dir` when supplied, otherwise the key; resolve under the hub |
| Scratch parent | `/data/lab-scratch` |
| Cycle interpreter | `python3.14` |
| Hub plans / plan reviews | `docs/plans` / `docs/audits` |
| Repo documents / plan reviews | `docs/dev` / `docs/dev` |
| Hub / repo execution audits | `docs/audits` / `docs/audits` |
| Write classification | `.claude/cycle/appendix-a-ignored-surfaces.md` |
| Read denylist | `.claude/cycle/appendix-b-read-denylist.md` |
| Protected metadata roots | `.claude/cycle/protected-roots.txt` |
| Documentation policy | `.claude/cycle/doc-sweep.md` |

## Mandatory framing sources

Opus reads hub `README.md`, `AGENTS.md`, the `COORDINATION.md` CURRENT/state
blocks and authoritative-state paragraph, and every active `docs/plans/`
file's `Status:` line. Read touched plans whole at framing, hub `CLAUDE.md`,
host `/home/owner/CLAUDE.md`, binding decisions, then each named target
repository's `AGENTS.md`. The owning repository's rules take precedence.
Do not duplicate this inventory in a second configuration file.

## Authority and local conventions

- Existing Seb decisions and numbered addenda bind. Preserve `SEB-GATE` and
  `AUTH-GATE` names in LAB plans; pending decisions belong to Seb. Local
  cycle commits are allowed by the commissioned workflow; release, push,
  publication, deployment and live actions require their existing gates.
- Hub AGENTS.md governs programme/repo document routing, the issue trackers,
  task board, coordination, append-only audits/ADRs and release adoption.
  Planning never performs those implementation/bookkeeping side effects.
- Build any commissioned LAB wheel through `scripts/build_wheel.sh`, never
  direct `python -m build`. Python 3.14 remains the baseline for maintained
  LAB environments. Target-repo policy supplies validation commands; use
  worktree source/import provenance for Python checks and source hashes for
  documentation/data checks.
- No `sudo`; no shared-service changes without the host's maintenance
  authority. Before inference, GPU, weights or root-related work, read
  `/home/owner/AGENTS.md` and `/home/owner/vllm/AGENTS.md`. Scratch stays on
  `/data`. LAB's model-selection freeze and data-residency rules still bind.
- OtherCo observations stop for Seb to route. Do not file in, vendor, fork,
  patch or checkout-import OtherCo code under a LAB cycle. Host and
  cross-ecosystem rules remain canonical in AGENTS.md/CLAUDE.md.
- [doc-sweep.md](doc-sweep.md) supplies LAB's documentation checks, lifecycle
  bindings, tracker schemas and interpretation exceptions. Its reserved
  actions remain reserved where relevant. Documentation-only sweeps read
  those bindings and applicable workspace rules; they do not inherit cycle
  model, scratch or host preflight requirements.

## Host preflight and fallback

Read [host-preflight.md](host-preflight.md) at preflight. Both checks must
pass before the baseline and any CLI call. Check exact trusted Git paths in
Codex configuration for the hub, target repos, fixed worktrees and probes.
`approvals_reviewer = "auto_review"` must be present for fallback readiness.
Never add trust or change host/config settings as an inferred repair.

Default approval is `never`. An on-request fallback is permitted only after
Seb's explicit per-cycle numbered addendum; the original containment and
full protected-boundary checks still apply. This profile itself does not
authorize fallback. Claude-lane authoring requires the existing
`.claude/settings.json` value `worktree.baseRef: "head"`.

## Decision history (read only when relevant)

- `docs/audits/2026-09-05_skill_slimming_decisions.md`
- `docs/audits/2026-09-09_cycle_model_routing.md`
- `docs/audits/2026-09-09_cycle_token_economy.md`
- `docs/audits/2026-09-11_cycle_effort_defaults.md`
- `docs/audits/2026-09-11_implementation_effort_default.md`
- `docs/audits/2026-09-11_cycle_opus_worker_routing.md`
- [Planning rationale](history/plan-cycle-rationale.md)
- [Implementation rationale](history/implementation-cycle-rationale.md)

The appendix tables and their historical hashes were relocated unchanged.
Compare current ignore sources under the existing protected-by-default
inventory rule; relocation does not bless later drift or widen exceptions.
