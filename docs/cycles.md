# Using the cycles plugin

The plugin adds six skills to Claude Code. You start each one yourself, and a step never starts the next one.

| Skill | What it does |
| --- | --- |
| `/cycles:cycle-spec <narrative file>` | Turns a description into clear statements that can be tested (optional) |
| `/cycles:cycle-plan <what to plan>` | Writes a plan in phases, with a check for each, and has it reviewed |
| `/cycles:cycle-implement <plan> phases=1,2` | Builds the named phases one part at a time in a separate copy of the code, then tests and reviews each part |
| `/cycles:cycle-review <pull request URL>` | Checks a pull request and fixes what it finds. **It can merge without asking again:** a pull request that `cycle-plan` or `cycle-implement` opened is merged once every check passes. Add `action=review` to stop before the merge. With the standard track, or for any other pull request, it merges only with `action=merge`. |
| `/cycles:cycle-docs` | Checks the documentation against the code |
| `/cycles:cycle-checkpoint` | Saves and restores progress; the other skills use it on their own |

## What you need

- Claude Code with access to Opus, Fable, Sonnet and Haiku
- the Codex command line tool, signed in. The version has to be 0.178.0.
- modelrouter in a Python 3.14 environment (step 1)
- Git 2.41 or later, a Git repository and a scratch folder outside it

## Set up a project

1. Install modelrouter from a copy of this repository:

   ```sh
   git clone https://github.com/sebneale/perspective-tooling
   python3.14 -m venv ~/.venvs/modelrouter
   ~/.venvs/modelrouter/bin/pip install ./perspective-tooling/packages/modelrouter
   ```

2. Install the plugin (this is the public address; the [README](../README.md) names the right one for each copy of the repository):

   ```sh
   claude plugin marketplace add sebneale/perspective-tooling
   claude plugin install cycles@cycle-skills --scope project
   ```

3. Copy the [profile template](../plugins/cycles/skills/cycle-plan/reference/hub-profile-template.md) to `.claude/cycle/HUB.md` in your project and fill in every field. The [field guide](../plugins/cycles/skills/cycle-plan/reference/hub-context.md) explains them. The `Explicit run` row names the Python that has modelrouter and the kind of data you work with, for example:

   ```text
   | Explicit run | python=/home/you/.venvs/modelrouter/bin/python class=internal |
   ```

4. Allow the two Codex models for that kind of data. Without these rows, every Codex run is refused. Create the folder with `mkdir -p ~/.config/modelrouter` and put this in `~/.config/modelrouter/run-approvals.toml`, with the same word in `data_classes` as after `class=`:

   ```toml
   schema_version = 2

   [[approved]]
   destination = "codex/gpt-6.3-astra"
   data_classes = ["internal"]
   approved_by = "Your name"
   approved_on = 2026-12-30

   [[approved]]
   destination = "codex/gpt-6.2-sol"
   data_classes = ["internal"]
   approved_by = "Your name"
   approved_on = 2026-12-30
   ```

   Only you may be able to change the file and its folder, or modelrouter ignores it:

   ```sh
   chmod 700 ~/.config/modelrouter
   chmod 600 ~/.config/modelrouter/run-approvals.toml
   ```

5. Tell Codex to trust the folders it works in. Without this, planning and building stop at the start, and a review stops as soon as it has to correct code. Add these entries to `~/.codex/config.toml`, with the path of your project and the scratch folder from your profile. The last folder name in the two `wt` entries is always `hub`, for the project itself:

   ```toml
   [projects."/home/you/my-project"]
   trust_level = "trusted"

   [projects."/home/you/my-scratch/implementation-cycle/wt/hub"]
   trust_level = "trusted"

   [projects."/home/you/my-scratch/review-cycle/wt/hub"]
   trust_level = "trusted"

   [projects."/home/you/my-scratch/implementation-cycle/writeprobe"]
   trust_level = "trusted"

   [projects."/home/you/my-scratch/implementation-cycle/writeprobe2"]
   trust_level = "trusted"
   ```

   The first entry is for every cycle. A review also uses the one with `review-cycle`, and building uses the three with `implementation-cycle`.

6. In a Claude Code session with Opus 5.6, type `/effort medium`. Specs, plans, builds and reviews run at medium, and they stop at the start if the session has another level. Then start with a small plan: `/cycles:cycle-plan <what you want>`.

   If you want a higher level, set it with `/effort` and ask for it too: with `supervisor=high` for a plan or a build, or in a message before you start a spec or a review.

## How thorough

By default, every plan, every part of a build and every pull request with code gets an independent review. A pull request that changes only documents gets the supervisor's check.

If you fill in the `Tracks` row of your profile, you can choose with `track=`, and the skill asks when you don't. This works for every skill in the table except `cycle-spec` and `cycle-checkpoint`:

- **full:** every part gets an independent review, and risky phases get one more check.
- **standard:** every plan and pull request gets an independent review. In a build, only the parts that are expensive to undo get one, and the supervisor accepts the rest.

A third track, `quick`, is planned and can't be used yet.
