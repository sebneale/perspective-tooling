# Using the cycles plugin

The plugin adds six skills to Claude Code. You start each one yourself, and a step never starts the next one.

| Skill | What it does |
| --- | --- |
| `/cycles:cycle-spec <narrative file>` | Turns a description into clear statements that can be tested (optional) |
| `/cycles:cycle-plan <what to plan>` | Writes a plan in phases, with a check for each, and has it reviewed |
| `/cycles:cycle-implement <plan> phases=1,2` | Builds the named phases one part at a time in a separate copy of the code, then tests and reviews each part |
| `/cycles:cycle-review <pull request URL>` | Checks a pull request and fixes what it finds. **It merges by default when every check passes.** Add `action=review` to stop before the merge. |
| `/cycles:cycle-docs` | Checks the documentation against the code |
| `/cycles:cycle-checkpoint` | Saves and restores progress; the other skills use it on their own |

## What you need

- Claude Code with access to Opus, Fable, Sonnet and Haiku
- the Codex command line tool, signed in
- modelrouter in a Python 3.14 environment
- a Git repository and a scratch folder outside it

## Set up a project

1. Install the plugin:

   ```sh
   claude plugin marketplace add sebneale/perspective-tooling
   claude plugin install cycles@cycle-skills --scope project
   ```

2. Copy the [profile template](../plugins/cycles/skills/cycle-plan/reference/hub-profile-template.md) to `.claude/cycle/HUB.md` in your project and fill in every field. The [field guide](../plugins/cycles/skills/cycle-plan/reference/hub-context.md) explains them. The `Explicit run` row names the Python that has modelrouter.
3. Approve the destinations that modelrouter may use, as described in the [modelrouter guide](../packages/modelrouter/README.md).
4. Start with a small plan: `/cycles:cycle-plan <what you want>`.

## How thorough

By default everything is checked. If you fill in the `Tracks` row of your profile, you can choose with `track=`, and the skill asks when you don't:

- **full:** every part gets an independent review, and risky phases get one more check.
- **standard:** an independent review where a change is expensive to undo. The supervisor accepts the rest.
- **quick:** the supervisor's checks only. For small fixes.
