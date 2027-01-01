#!/usr/bin/env bash
# Bundle checker and copy installer corpus: synthetic bundles and hubs under the temp dir only;
# the real bundle and the real home are never written; no model calls or network.
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export CYCLE_PYTHON="${CYCLE_PYTHON:-python3}"
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/bdc.XXXXXX")
# The checker reports resolved paths, so the temp dir is named from the root and without links.
T=$(cd -- "$T" && pwd -P)
# Some cases make directories read-only; a case that fails must not leave them behind.
trap 'chmod -R u+rwx -- "$T" 2> /dev/null || true; rm -rf -- "$T"' EXIT
# Git must see neither the host's configuration, nor a repository above the temp dir, nor one
# that the caller's environment names (a Git hook exports GIT_DIR).
for name in "${!GIT_@}"; do unset "$name"; done
export HOME="$T/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_CEILING_DIRECTORIES="$T"
mkdir -p "$HOME"
umask 022
CK="$HERE/check_bundle.sh"
REF=skills/cycle-checkpoint/reference
LIST="$REF/plugin_files.sha256"
count=0
bad() { printf 'FAIL %s\n' "$1"; exit 1; }
ok() { count=$((count + 1)); }
# expect <exit> <pattern> <label> <command...>: that exit and one stdout line matching the pattern.
expect() {
  local want="$1" pattern="$2" label="$3" rc=0; shift 3
  out=$("$@" 2> "$T/stderr") || rc=$?
  # shellcheck disable=SC2053
  [[ "$rc" == "$want" && "$out" != *$'\n'* && "$out" == $pattern ]] || bad "$label (exit=$rc output=$out)"
  ok
}
fingerprint() {
  (cd -- "$1" && find . -mindepth 1 -printf '%y %m %p %l\n' | LC_ALL=C sort &&
    find . -type f -exec sha256sum {} + | LC_ALL=C sort) | sha256sum
}
# refused <reason> <label> <tree> <command...>: one BUNDLE FAIL line, exit 1 and the tree untouched.
refused() {
  local reason="$1" label="$2" tree="$3" before; shift 3
  before=$(fingerprint "$tree")
  expect 1 "BUNDLE FAIL $reason" "$label" "$@"
  [[ "$before" == "$(fingerprint "$tree")" ]] || bad "$label: the refusal changed $tree"
  ok
}
check() { bash "$CK" "$@"; }
inst() { local source="$1"; shift; bash "$source/$REF/install_bundle.sh" "$@"; }
rewrite() { check --write "$1" > /dev/null; }
# A small plugin source that carries the real checker and installer.
new_source() {
  local s="$1" skill
  mkdir -p "$s/.claude-plugin" "$s/hooks" "$s/agents" "$s/$REF" "$s/skills/cycle-plan/reference/old"
  printf '{"name": "fixture", "version": "1.0.0"}\n' > "$s/.claude-plugin/plugin.json"
  printf '{"hooks": {}}\n' > "$s/hooks/hooks.json"
  printf -- '---\nname: helper\ndescription: Fixture agent.\n---\nBody.\n' > "$s/agents/helper.md"
  for skill in cycle-checkpoint cycle-plan; do
    printf -- '---\nname: %s\ndescription: Fixture skill.\n---\nBody.\n' "$skill" > "$s/skills/$skill/SKILL.md"
  done
  cp -- "$HERE/check_bundle.sh" "$HERE/install_bundle.sh" "$s/$REF/"
  # The fixture does not inherit the modes of the tree this corpus runs from.
  chmod 755 "$s/$REF/check_bundle.sh" "$s/$REF/install_bundle.sh"
  printf '#!/usr/bin/env bash\necho tool\n' > "$s/skills/cycle-plan/reference/tool.sh"
  # A mode that a plain copy under this umask would not keep.
  chmod 775 "$s/skills/cycle-plan/reference/tool.sh"
  printf 'notes one\n' > "$s/skills/cycle-plan/reference/notes.md"
  printf 'only\n' > "$s/skills/cycle-plan/reference/old/only.md"
  rewrite "$s"
}
copy() { rm -rf -- "$2"; cp -a -- "$1" "$2"; }
new_hub() { rm -rf -- "$1"; mkdir -p -- "$1"; }
V1="$T/v1"; M="$T/m"
new_source "$V1"
MANIFEST1="$V1/$REF/bundle_manifest.sha256"
OK9='BUNDLE OK 9 files manifest=[0-9a-f]*'

# --- Checker: hashes of skills/ and agents/ ---
expect 0 "$OK9" 'a written bundle verifies' check "$V1"
want=$(sha256sum < "$MANIFEST1")
[[ "$out" == "BUNDLE OK 9 files manifest=${want:0:12}" ]] || bad "identity is not the manifest hash: $out"; ok
copy "$V1" "$M"; printf 'x\n' >> "$M/agents/helper.md"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=agents/helper.md' 'changed file' check "$M"
copy "$V1" "$M"; rm "$M/skills/cycle-plan/reference/notes.md"
expect 1 'BUNDLE DRIFT changed=0 missing=1 extra=0 first=skills/cycle-plan/reference/notes.md' 'missing file' check "$M"
copy "$V1" "$M"; printf 'new\n' > "$M/skills/cycle-plan/reference/new.md"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=skills/cycle-plan/reference/new.md' 'extra file in a bundle directory' check "$M"
copy "$V1" "$M"; mkdir -p "$M/skills/own-skill"; printf 'mine\n' > "$M/skills/own-skill/SKILL.md"
expect 0 "$OK9" "a host's own skill is not the bundle's" check "$M"
copy "$V1" "$M"; rm "$M/$REF/bundle_manifest.sha256"
# Compared as text, not as a pattern: the name of the temp dir may hold pattern characters.
rc=0; out=$(check "$M" 2> "$T/stderr") || rc=$?
[[ "$rc" == 1 && "$out" == "BUNDLE UNVERSIONED — no manifest at $M/$REF/bundle_manifest.sha256; run check_bundle.sh --write $M" ]] || bad "no manifest (exit=$rc output=$out)"; ok
copy "$V1" "$M"; printf 'garbage\n' >> "$M/$REF/bundle_manifest.sha256"
refused 'invalid manifest' 'manifest line of another shape' "$M" check "$M"
copy "$V1" "$M"; head -n 1 "$MANIFEST1" >> "$M/$REF/bundle_manifest.sha256"
refused 'invalid manifest' 'path listed twice' "$M" check "$M"
for path in ../outside skills/../outside /etc/hostname hooks/hooks.json .claude-plugin/plugin.json stubs/old-skill/SKILL.md; do
  copy "$V1" "$M"; printf '%064d  %s\n' 0 "$path" >> "$M/$REF/bundle_manifest.sha256"
  refused 'unsafe manifest path' "manifest path $path" "$M" check "$M"
done
copy "$V1" "$M"; mv "$M/skills/cycle-plan/reference/notes.md" "$T/notes.md"
ln -s "$T/notes.md" "$M/skills/cycle-plan/reference/notes.md"
refused 'symlink in bundle path' 'symlinked bundle file' "$M" check "$M"
copy "$V1" "$M"; mv "$M/skills/cycle-plan/reference" "$T/reference-moved"
ln -s "$T/reference-moved" "$M/skills/cycle-plan/reference"
refused 'symlink in bundle path' 'symlinked directory inside the bundle' "$M" check "$M"
rm -rf "$T/reference-moved"
copy "$V1" "$M"; mv "$M/$REF/bundle_manifest.sha256" "$T/manifest-moved"
ln -s "$T/manifest-moved" "$M/$REF/bundle_manifest.sha256"
printf 'changed\n' >> "$M/agents/helper.md"
printf '{}\n' > "$M/hooks/hooks.json"
refused 'symlink manifest' 'writing through a symlinked manifest' "$M" check --write "$M"
cmp -s "$T/manifest-moved" "$MANIFEST1" || bad 'a symlinked manifest was written through'; ok
copy "$V1" "$M"
expect 0 'BUNDLE OK 10 files manifest=[0-9a-f]*' 'manifest written outside the bundle' check --manifest "$T/outside.sha256" --write "$M"
expect 0 'BUNDLE OK 10 files manifest=[0-9a-f]*' 'manifest read from outside the bundle' check --manifest "$T/outside.sha256" "$M"
# The wiring is compared whichever manifest is read, and a manifest written elsewhere describes
# the tree as it is: the tree is not touched, so a stale wiring list stays stale.
printf ' \n' >> "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=hooks/hooks.json' 'wiring change against a manifest outside the bundle' check --manifest "$T/outside.sha256" "$M"
before=$(fingerprint "$M")
expect 0 'BUNDLE OK 10 files manifest=[0-9a-f]*' 'a second manifest written outside the bundle' check --manifest "$T/outside2.sha256" --write "$M"
[[ "$before" == "$(fingerprint "$M")" ]] || bad 'writing a manifest outside the bundle changed the tree'; ok

# --- Checker: the default effort of the supervisor (lint) ---
ROLES=skills/cycle-plan/reference/claude-roles.md
printf '| Supervisor of plans | the cycle skill | `m` | `medium` |\n| Supervisor of reviews | the cycle skill | `m` | `medium` |\n| Reviewer | `r` | `m` | `high` |\n' > "$T/roles.md"
copy "$V1" "$T/lint"; cp -- "$T/roles.md" "$T/lint/$ROLES"
for skill in cycle-spec:none cycle-plan:'`supervisor=medium`' cycle-implement:'Opus supervision defaults to `medium`' cycle-review:'echo "$CLAUDE_EFFORT"'; do
  mkdir -p "$T/lint/skills/${skill%%:*}"
  printf -- '---\nname: %s\ndescription: Fixture skill.\n---\n%s\n' "${skill%%:*}" "${skill#*:}" > "$T/lint/skills/${skill%%:*}/SKILL.md"
done
# lint_case <hits> <label> <file> <sed expression>: one change to a bundle that is right
lint_case() {
  local want="$1" label="$2" file="$3" rc=1; copy "$T/lint" "$M"
  sed -i "$4" "$M/$file"; rewrite "$M"; [[ "$want" != 0 ]] || rc=0
  expect "$rc" "BUNDLE OK 13 files manifest=[0-9a-f]* lint=$want" "$label" check --lint "$M"
}
lint_case 0 'supervisor default at medium' "$ROLES" ''
lint_case 1 'a supervisor row at high' "$ROLES" '2s/`medium`/`high`/'
lint_case 1 'a missing supervisor row' "$ROLES" 2d
lint_case 1 'a plan skill that names high' skills/cycle-plan/SKILL.md 's/=medium/=high/'
lint_case 1 'an implementation skill that names high' skills/cycle-implement/SKILL.md 's/`medium`/`high`/'
lint_case 1 'a review skill without the effort check' skills/cycle-review/SKILL.md 's/.CLAUDE_EFFORT//'
for skill in cycle-spec cycle-plan cycle-implement cycle-review; do
  lint_case 1 "$skill with its own effort" "skills/$skill/SKILL.md" '3a effort: medium'
done

# --- Checker: the plugin's own wiring (plugin.json and hooks.json) ---
[[ $(cut -c67- "$V1/$LIST") == $'.claude-plugin/plugin.json\nhooks/hooks.json' ]] || bad 'wiring list contents'; ok
grep -q "  $LIST\$" "$MANIFEST1" || bad 'the manifest does not cover the wiring list'; ok
copy "$V1" "$M"; printf ' \n' >> "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=hooks/hooks.json' 'changed hooks.json' check "$M"
copy "$V1" "$M"; printf '{"name": "fixture", "version": "1.0.1"}\n' > "$M/.claude-plugin/plugin.json"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=.claude-plugin/plugin.json' 'changed plugin.json' check "$M"
printf '{}\n' > "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=2 missing=0 extra=0 first=.claude-plugin/plugin.json' 'both wiring files changed' check "$M"
expect 1 'BUNDLE DRIFT changed=2 missing=0 extra=0 first=.claude-plugin/plugin.json lint=0 budget=OK' 'wiring change under the release flags' check --lint --budget "$M"
copy "$V1" "$M"; rm "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=0 missing=1 extra=0 first=hooks/hooks.json' 'hooks.json removed' check "$M"
rm -r "$M/hooks" "$M/.claude-plugin"
expect 1 'BUNDLE DRIFT changed=0 missing=2 extra=0 first=.claude-plugin/plugin.json' 'all wiring removed' check "$M"
copy "$V1" "$M"; cp "$M/hooks/hooks.json" "$T/hooks.json"; ln -sf "$T/hooks.json" "$M/hooks/hooks.json"
refused 'symlink in bundle path' 'symlinked hooks.json' "$M" check "$M"
refused 'symlink in bundle path' 'writing with a symlinked hooks.json' "$M" check --write "$M"
copy "$V1" "$M"; mv "$M/hooks" "$T/hooks-dir"; ln -s "$T/hooks-dir" "$M/hooks"
refused 'symlink in bundle path' 'symlinked hooks directory' "$M" check "$M"
rm -rf "$T/hooks-dir"
copy "$V1" "$M"; cp "$M/.claude-plugin/plugin.json" "$T/plugin.json"; ln -sf "$T/plugin.json" "$M/.claude-plugin/plugin.json"
refused 'symlink in bundle path' 'symlinked plugin.json' "$M" check "$M"
copy "$V1" "$M"; mv "$M/.claude-plugin" "$T/plugin-dir"; ln -s "$T/plugin-dir" "$M/.claude-plugin"
refused 'symlink in bundle path' 'symlinked plugin manifest directory' "$M" check "$M"
rm -rf "$T/plugin-dir"
copy "$V1" "$M"; rm "$M/hooks/hooks.json"; mkdir "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=0 missing=1 extra=0 first=hooks/hooks.json' 'directory where hooks.json was' check "$M"
refused 'plugin file is not a regular file: hooks/hooks.json' 'writing with a directory where hooks.json was' "$M" check --write "$M"
# A hand-edited list is refused or reported even when the manifest is made to agree with it.
agree() {
  local h; h=$(sha256sum < "$1/$LIST")
  sed -i "s|^[0-9a-f]\{64\}  $LIST\$|${h%% *}  $LIST|" "$1/$REF/bundle_manifest.sha256"
}
copy "$V1" "$M"; sed -i '/hooks\.json$/d' "$M/$LIST"; agree "$M"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=hooks/hooks.json' 'wiring list shortened by hand' check "$M"
copy "$V1" "$M"; : > "$M/$LIST"; agree "$M"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=2 first=.claude-plugin/plugin.json' 'wiring list emptied by hand' check "$M"
copy "$V1" "$M"; grep "  skills/cycle-plan/SKILL.md\$" "$MANIFEST1" >> "$M/$LIST"; agree "$M"
refused 'invalid plugin file list' 'wiring list names another file' "$M" check "$M"
copy "$V1" "$M"; sed -i '/hooks\.json$/d' "$M/$LIST"; grep "  skills/cycle-plan/SKILL.md\$" "$MANIFEST1" >> "$M/$LIST"; agree "$M"
refused 'invalid plugin file list' 'wiring list names another file in place of hooks.json' "$M" check "$M"
copy "$V1" "$M"; head -n 1 "$V1/$LIST" >> "$M/$LIST"; agree "$M"
refused 'invalid plugin file list' 'wiring list names a file twice' "$M" check "$M"
copy "$V1" "$M"; printf 'garbage\n' > "$M/$LIST"; agree "$M"
refused 'invalid plugin file list' 'wiring list of another shape' "$M" check "$M"
copy "$V1" "$M"; rm "$M/$LIST"
expect 1 "BUNDLE DRIFT changed=0 missing=1 extra=0 first=$LIST" 'wiring list removed' check "$M"
rewrite "$M"
cmp -s "$M/$LIST" "$V1/$LIST" && cmp -s "$M/$REF/bundle_manifest.sha256" "$MANIFEST1" || bad 'writing did not restore the wiring list'; ok
printf ' \n' >> "$M/hooks/hooks.json"; rewrite "$M"
expect 0 "$OK9" 'a wiring change written on purpose verifies' check "$M"
[[ "$out" != "BUNDLE OK 9 files manifest=${want:0:12}" ]] || bad 'a wiring change kept the manifest identity'; ok
# The list names the wiring files the plugin has. One added or removed later is reported.
copy "$V1" "$M"; rm -r "$M/hooks"; rewrite "$M"
[[ $(cut -c67- "$M/$LIST") == '.claude-plugin/plugin.json' ]] || bad 'the wiring list of a plugin without hooks'; ok
expect 0 "$OK9" 'a plugin without hooks verifies' check "$M"
mkdir "$M/hooks"; printf '{"hooks": {}}\n' > "$M/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=hooks/hooks.json' 'hooks.json added after the list was written' check "$M"
copy "$V1" "$M"; rm -r "$M/hooks" "$M/.claude-plugin"; rewrite "$M"
[[ -f "$M/$LIST" && ! -s "$M/$LIST" ]] || bad 'the wiring list of a tree without wiring is not empty'; ok
expect 0 "$OK9" 'a tree rewritten without wiring verifies' check "$M"
# Without the list the wiring cannot be compared. That is reported and never passed.
copy "$V1" "$M"; rm "$M/$LIST"; sed -i "\|  $LIST\$|d" "$M/$REF/bundle_manifest.sha256"
expect 1 "BUNDLE DRIFT changed=0 missing=1 extra=0 first=$LIST" 'plugin with no wiring list and no manifest line for it' check "$M"
# What a root holds decides first, then its name: only a directory called .claude that has no
# plugin manifest directory is taken for a copy installation.
mkdir "$T/odd"; copy "$V1" "$T/odd/.claude"; printf ' \n' >> "$T/odd/.claude/hooks/hooks.json"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=hooks/hooks.json' 'plugin in a directory called .claude' check "$T/odd/.claude"
mkdir -p "$T/deep/.claude"; copy "$V1" "$T/deep/.claude/plugin"
rm -r "$T/deep/.claude/plugin/hooks" "$T/deep/.claude/plugin/.claude-plugin"
expect 1 'BUNDLE DRIFT changed=0 missing=2 extra=0 first=.claude-plugin/plugin.json' 'plugin below a directory called .claude' check "$T/deep/.claude/plugin"

# --- Checker: usage, lint and budget ---
refused 'usage' 'no root' "$V1" check
refused 'usage' 'two roots' "$V1" check "$V1" "$V1"
refused 'usage' 'unknown option' "$V1" check --frobnicate "$V1"
refused 'usage' 'legacy without write' "$V1" check --legacy "$V1"
refused 'usage' 'write with lint' "$V1" check --write --lint "$V1"
refused '*No such file or directory*' 'missing root' "$V1" check "$T/absent"
rc=0; out=$(env -u CYCLE_PYTHON bash "$CK" "$V1" 2> "$T/stderr") || rc=$?
[[ "$rc" != 0 && -z "$out" ]] && grep -q 'CYCLE_PYTHON is unset' "$T/stderr" || bad "unset interpreter (exit=$rc output=$out)"; ok
expect 0 "$OK9 lint=0 budget=OK" 'lint and budget pass' check --lint --budget "$V1"
copy "$V1" "$M"; printf 'owner: P%s\n' BA > "$M/skills/cycle-plan/reference/host.md"; rewrite "$M"
expect 1 'BUNDLE OK 10 files manifest=* lint=1' 'host name in a bundle file' check --lint "$M"
copy "$V1" "$M"; mkdir "$M/skills/cycle-plan/reference/fixtures"
printf 'owner: P%s\n' BA > "$M/skills/cycle-plan/reference/fixtures/host.md"; rewrite "$M"
expect 1 'BUNDLE OK 10 files manifest=* lint=1' 'host name in a fixture' check --lint "$M"
copy "$V1" "$M"; mkdir "$M/skills/cycle-plan/reference/fixtures"
printf 'argv\0/home/s%s/work\0' eb > "$M/skills/cycle-plan/reference/fixtures/host.argv"; rewrite "$M"
expect 1 'BUNDLE OK 10 files manifest=* lint=1' 'host name in a binary fixture' check --lint "$M"
copy "$V1" "$M"; printf -- '---\nname: cycle-plan\n---\nBody.\n' > "$M/skills/cycle-plan/SKILL.md"; rewrite "$M"
expect 1 "$OK9 lint=1" 'skill without a description' check --lint "$M"
copy "$V1" "$M"; printf -- '---\nname: other\ndescription: Fixture skill.\n---\nBody.\n' > "$M/skills/cycle-plan/SKILL.md"; rewrite "$M"
expect 1 "$OK9 lint=1" 'skill named unlike its directory' check --lint "$M"
copy "$V1" "$M"; printf -- '---\ndescription: Fixture skill.\n---\nBody.\n' > "$M/skills/cycle-plan/SKILL.md"; rewrite "$M"
expect 1 "$OK9 lint=1" 'skill without a name' check --lint "$M"
copy "$V1" "$M"; printf -- '---\nname: helper\n---\nBody.\n' > "$M/agents/helper.md"; rewrite "$M"
expect 1 "$OK9 lint=1" 'agent without a description' check --lint "$M"
# Every word the lint knows is caught, and only as a whole word. Each is put together here from
# two halves, so that this file does not trip the lint it tests.
for pair in S:eb s:eb S:EB S:EB-GATE p:ba-scratch P:BA Soci:era fa:net six:feet; do
  word="${pair%%:*}${pair#*:}"
  copy "$V1" "$M"; printf 'owner: %s\n' "$word" > "$M/skills/cycle-plan/reference/host.md"; rewrite "$M"
  expect 1 'BUNDLE OK 10 files manifest=* lint=1' "lint word ${pair%%:*}+${pair#*:}" check --lint "$M"
  copy "$V1" "$M"; printf 'owner: x%sx\n' "$word" > "$M/skills/cycle-plan/reference/host.md"; rewrite "$M"
  expect 0 'BUNDLE OK 10 files manifest=* lint=0' "lint word ${pair%%:*}+${pair#*:} inside a longer word" check --lint "$M"
done
copy "$V1" "$M"; mkdir "$M/skills/cycle-plan/reference/forge"
printf 'Forge notes.\n' > "$M/skills/cycle-plan/reference/forge/api.md"; rewrite "$M"
expect 1 'BUNDLE OK 10 files manifest=* lint=1' 'forge note without its verification line' check --lint "$M"
printf 'verified against: fixture 1.0\nForge notes.\n' > "$M/skills/cycle-plan/reference/forge/api.md"; rewrite "$M"
expect 0 'BUNDLE OK 10 files manifest=* lint=0' 'forge note with its verification line' check --lint "$M"
printf 'Forge notes.\nmore\nmore\nverified against: fixture 1.0\n' > "$M/skills/cycle-plan/reference/forge/api.md"; rewrite "$M"
expect 1 'BUNDLE OK 10 files manifest=* lint=1' 'forge note with its verification line below the third line' check --lint "$M"
copy "$V1" "$M"; { cat "$V1/skills/cycle-checkpoint/SKILL.md"; printf 'line\n%.0s' {1..196}; } > "$M/skills/cycle-checkpoint/SKILL.md"; rewrite "$M"
expect 1 "$OK9 budget=FAIL:skills/cycle-checkpoint/SKILL.md lines=201 cap=200 *" 'skill over its line budget' check --budget "$M"
copy "$V1" "$M"; { cat "$V1/skills/cycle-checkpoint/SKILL.md"; printf 'line\n%.0s' {1..195}; } > "$M/skills/cycle-checkpoint/SKILL.md"; rewrite "$M"
expect 0 "$OK9 budget=OK" 'skill at its line budget' check --budget "$M"
copy "$V1" "$M"; { cat "$V1/skills/cycle-plan/SKILL.md"; printf 'line\n%.0s' {1..236}; } > "$M/skills/cycle-plan/SKILL.md"; rewrite "$M"
expect 1 "$OK9 budget=FAIL:skills/cycle-plan/SKILL.md lines=241 cap=240 *" 'another skill over its own line budget' check --budget "$M"
# The frontmatter fields have budgets of their own: 500 for the description, 300 for when_to_use.
long() { printf 'x%.0s' $(seq "$1"); }
skill() { printf -- '---\nname: cycle-plan\ndescription: %s\nwhen_to_use: %s\n---\nBody.\n' "$1" "$2" > "$M/skills/cycle-plan/SKILL.md"; rewrite "$M"; }
copy "$V1" "$M"; skill "$(long 501)" short
expect 1 "$OK9 budget=FAIL:skills/cycle-plan/SKILL.md * description=501/500 when_to_use=5/300 *" 'description over its budget' check --budget "$M"
copy "$V1" "$M"; skill "$(long 500)" "$(long 300)"
expect 0 "$OK9 budget=OK" 'description and when_to_use at their budgets' check --budget "$M"
copy "$V1" "$M"; skill short "$(long 301)"
expect 1 "$OK9 budget=FAIL:skills/cycle-plan/SKILL.md * description=5/500 when_to_use=301/300 *" 'when_to_use over its budget' check --budget "$M"
copy "$V1" "$M"; rm "$M/$REF/bundle_manifest.sha256" "$M/$LIST"
expect 0 'BUNDLE OK 8 files manifest=[0-9a-f]*' 'legacy manifest of an unversioned tree' check --write --legacy --manifest "$T/legacy-check.sha256" "$M"
[[ ! -e "$M/$LIST" && ! -e "$M/$REF/bundle_manifest.sha256" ]] || bad 'a legacy write changed the tree'; ok
expect 0 'BUNDLE OK 8 files manifest=[0-9a-f]*' 'legacy manifest written inside the tree' check --write --legacy "$M"
[[ ! -e "$M/$LIST" ]] || bad 'a legacy write made a wiring list'; ok

# --- Installer: refusals come before any write ---
HUB="$T/hub"; new_hub "$HUB"
refused 'usage: install_bundle.sh <hub-root> \[options\]' 'installer without a hub' "$HUB" inst "$V1"
refused '*No such file or directory*' 'hub that does not exist' "$HUB" inst "$V1" "$T/absent"
refused 'unknown option' 'unknown installer option' "$HUB" inst "$V1" "$HUB" --frobnicate
refused 'invalid mode' 'unknown mode' "$HUB" inst "$V1" "$HUB" --mode sideways
refused 'pop from empty list' 'option without its value' "$HUB" inst "$V1" "$HUB" --mode
refused 'upgrade needs a previous manifest' 'upgrade of an empty hub' "$HUB" inst "$V1" "$HUB" --mode upgrade
new_hub "$T/hub-link"; mkdir "$T/elsewhere"; ln -s "$T/elsewhere" "$T/hub-link/.claude"
refused 'symlink destination' 'symlinked .claude' "$T/hub-link" inst "$V1" "$T/hub-link"
[[ -z "$(ls -A "$T/elsewhere")" ]] || bad 'the installer wrote through a symlinked .claude'; ok
copy "$V1" "$M"; printf 'x\n' >> "$M/agents/helper.md"
refused 'source bundle drift' 'source changed after its manifest' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; rm "$M/skills/cycle-plan/reference/notes.md"
refused 'source bundle drift' 'source file missing' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; printf 'garbage\n' >> "$M/$REF/bundle_manifest.sha256"
refused 'invalid manifest' 'source manifest of another shape' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; printf '%064d  ../outside\n' 0 >> "$M/$REF/bundle_manifest.sha256"
refused 'unsafe manifest path' 'source manifest path outside the bundle' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; printf '%064d  skills/../outside\n' 0 >> "$M/$REF/bundle_manifest.sha256"
refused 'unsafe manifest path' 'source manifest path that climbs out of the bundle' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; cp "$M/agents/helper.md" "$T/helper.md"; ln -sf "$T/helper.md" "$M/agents/helper.md"
refused 'symlink in bundle path' 'symlinked source file' "$HUB" inst "$M" "$HUB"
copy "$V1" "$M"; mv "$M/skills/cycle-plan/reference" "$T/reference-moved"
ln -s "$T/reference-moved" "$M/skills/cycle-plan/reference"
refused 'symlink in bundle path' 'symlinked directory inside the source' "$HUB" inst "$M" "$HUB"
rm -rf "$T/reference-moved"
[[ -z "$(ls -A "$HUB")" ]] || bad 'a refused install left files in the hub'; ok
rc=0; out=$(env -u CYCLE_PYTHON bash "$V1/$REF/install_bundle.sh" "$HUB" 2> "$T/stderr") || rc=$?
[[ "$rc" != 0 && -z "$out" && -z "$(ls -A "$HUB")" ]] && grep -q 'CYCLE_PYTHON is unset' "$T/stderr" || bad "installer with no interpreter (exit=$rc output=$out)"; ok

# --- Installer: fresh install ---
expect 0 "$OK9 extra=0 modified=0" 'fresh install' inst "$V1" "$HUB"
D="$HUB/.claude"
cmp -s "$D/$REF/bundle_manifest.sha256" "$MANIFEST1" || bad 'installed manifest differs from the source'; ok
(cd "$D" && sha256sum -c --quiet "$REF/bundle_manifest.sha256") > /dev/null 2>&1 || bad 'installed files differ from the manifest'; ok
[[ $(stat -c %a "$D/skills/cycle-plan/reference/tool.sh") == 775 && $(stat -c %a "$D/skills/cycle-plan/reference/notes.md") == 644 ]] || bad 'file modes not kept'; ok
[[ ! -e "$D/hooks" && ! -e "$D/.claude-plugin" && ! -e "$HUB/hooks" ]] || bad 'the plugin wiring was copied into the hub'; ok
[[ $(cd "$D" && find . -type f | wc -l) == 10 ]] || bad 'the install wrote files outside the manifest'; ok
expect 0 "$OK9" 'an installed copy verifies without plugin wiring' check "$D"
expect 0 "$OK9" 'an installed copy given with a trailing slash' check "$D/"
expect 0 "$OK9" 'an installed copy given as the working directory' eval 'cd "$D" && check .'
ln -s "$D" "$T/claude-link"
expect 0 "$OK9" 'an installed copy reached through a link of another name' check "$T/claude-link"
mkdir "$D/hooks"; printf '{"mine": true}\n' > "$D/hooks/hooks.json"
expect 0 "$OK9" "a hub's own hooks file is not the plugin's" check "$D"
rm -r "$D/hooks"
cp -a "$D" "$T/copy-real"; mkdir "$T/hub-link2"; ln -s "$T/copy-real" "$T/hub-link2/.claude"
expect 0 "$OK9" 'a copy that .claude links to' check "$T/hub-link2/.claude"
# Under any other name a tree with the list and no wiring is compared: it may be a plugin that
# lost its manifest, which must not read as a copy.
expect 1 'BUNDLE DRIFT changed=0 missing=2 extra=0 first=.claude-plugin/plugin.json' 'a copy kept under another name is compared as a plugin' check "$T/copy-real"
new_hub "$T/hub-fresh"
expect 0 "$OK9 extra=0 modified=0" 'explicit fresh install' inst "$V1" "$T/hub-fresh" --mode fresh
refused 'fresh destination already contains bundle directories' 'fresh over an installed bundle' "$T/hub-fresh" inst "$V1" "$T/hub-fresh" --mode fresh
new_hub "$T/hub-own"; mkdir -p "$T/hub-own/.claude/skills/own-skill"; printf 'mine\n' > "$T/hub-own/.claude/skills/own-skill/SKILL.md"
expect 0 "$OK9 extra=0 modified=0" "fresh install beside a hub's own skill" inst "$V1" "$T/hub-own"
[[ $(< "$T/hub-own/.claude/skills/own-skill/SKILL.md") == mine ]] || bad "the hub's own skill was changed"; ok
new_hub "$T/hub-old"; mkdir -p "$T/hub-old/.claude/skills/cycle-plan"; printf 'old\n' > "$T/hub-old/.claude/skills/cycle-plan/SKILL.md"
refused 'unversioned destination; pass --legacy-manifest <path>' 'bundle directories without a manifest' "$T/hub-old" inst "$V1" "$T/hub-old"
refused 'fresh destination already contains bundle directories' 'fresh over unversioned directories' "$T/hub-old" inst "$V1" "$T/hub-old" --mode fresh

# --- Installer: upgrade of a hub that is not a Git repository ---
# Version two changes notes.md, drops tool.sh and old/only.md, and adds added.md.
V2="$T/v2"; copy "$V1" "$V2"
printf 'notes two\n' > "$V2/skills/cycle-plan/reference/notes.md"
rm -r "$V2/skills/cycle-plan/reference/tool.sh" "$V2/skills/cycle-plan/reference/old"
printf 'added\n' > "$V2/skills/cycle-plan/reference/added.md"
rewrite "$V2"
OK8='BUNDLE OK 8 files manifest=[0-9a-f]*'
B="$T/backup"
refused 'replacement requires --backup <abs dir outside .claude>' 'upgrade without a backup' "$HUB" inst "$V2" "$HUB"
refused 'replacement requires --backup <abs dir outside .claude>' 'reinstall without a backup' "$HUB" inst "$V1" "$HUB"
refused 'replacement requires --backup <abs dir outside .claude>' 'upgrade without a backup, dirty allowed' "$HUB" inst "$V2" "$HUB" --dirty-ok
refused 'backup must be an absolute directory outside .claude' 'relative backup' "$HUB" inst "$V2" "$HUB" --backup backup
refused 'backup must be outside .claude' 'backup inside .claude' "$HUB" inst "$V2" "$HUB" --backup "$D/backup"
refused 'backup must be outside .claude' 'backup is .claude' "$HUB" inst "$V2" "$HUB" --backup "$D"
[[ ! -e "$B" && ! -e "$HUB/backup" ]] || bad 'a refused upgrade made a backup directory'; ok
before=$(cd "$D" && find . -type f -printf '%P\n' | LC_ALL=C sort)
expect 0 "$OK8 extra=0 modified=0" 'upgrade with a backup' inst "$V2" "$HUB" --backup "$B"
[[ $(< "$D/skills/cycle-plan/reference/notes.md") == 'notes two' && $(< "$D/skills/cycle-plan/reference/added.md") == added ]] || bad 'upgrade did not write the new files'; ok
[[ ! -e "$D/skills/cycle-plan/reference/tool.sh" && ! -e "$D/skills/cycle-plan/reference/old" ]] || bad 'upgrade left a dropped file or its empty directory'; ok
cmp -s "$D/$REF/bundle_manifest.sha256" "$V2/$REF/bundle_manifest.sha256" || bad 'upgrade did not refresh the manifest'; ok
tars=("$B"/bundle-backup-*.tar)
[[ ${#tars[@]} == 1 && -f "${tars[0]}" ]] || bad 'upgrade did not make exactly one backup'; ok
[[ $(tar -xOf "${tars[0]}" skills/cycle-plan/reference/notes.md) == 'notes one' ]] || bad 'the backup does not hold the replaced file'; ok
# The names are read once, not piped into `grep -q`: that ends at the first match, and under
# pipefail a tar still writing then fails the pipeline although the name was found.
held=$(tar -tf "${tars[0]}" | LC_ALL=C sort)
grep -qx 'skills/cycle-plan/reference/old/only.md' <<< "$held" || bad 'the backup does not hold the dropped file'; ok
if grep -q 'added\.md' <<< "$held"; then bad 'the backup holds a file that was not replaced'; fi; ok
# This upgrade rewrites or drops every file of the old install, so the backup holds them all.
[[ "$held" == "$before" ]] || bad 'the backup does not hold every replaced and dropped file'; ok
expect 0 "$OK8" 'an upgraded copy verifies' check "$D"
expect 0 "$OK9 extra=0 modified=0" 'a second replacement with the same backup directory' inst "$V1" "$HUB" --backup "$B"
tars=("$B"/bundle-backup-*.tar)
[[ ${#tars[@]} == 2 ]] || bad 'a second replacement did not add a second backup'; ok
[[ $(tar -xOf "${tars[0]}" skills/cycle-plan/reference/notes.md) == 'notes one' && $(tar -xOf "${tars[1]}" skills/cycle-plan/reference/notes.md) == 'notes two' ]] || bad 'the two backups do not hold the two replaced versions'; ok
# Local changes are never overwritten without a word from the owner.
installed() { new_hub "$1"; inst "$V1" "$1" > /dev/null; }
H="$T/hub-mod"; installed "$H"; printf 'local\n' >> "$H/.claude/agents/helper.md"
refused 'locally changed files modified=1 first=agents/helper.md; pass --keep-modified' 'locally changed file' "$H" inst "$V2" "$H" --backup "$B"
expect 0 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=agents/helper.md modified=1' 'local change kept on request' inst "$V2" "$H" --backup "$B" --keep-modified
[[ $(tail -n 1 "$H/.claude/agents/helper.md") == local && $(< "$H/.claude/skills/cycle-plan/reference/notes.md") == 'notes two' ]] || bad 'keep-modified did not keep the change and install the rest'; ok
H="$T/hub-drop"; installed "$H"; printf 'local\n' >> "$H/.claude/skills/cycle-plan/reference/tool.sh"
refused 'locally changed files modified=1 first=skills/cycle-plan/reference/tool.sh; pass --keep-modified' 'locally changed file that the new bundle drops' "$H" inst "$V2" "$H" --backup "$B"
expect 0 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=skills/cycle-plan/reference/tool.sh modified=1' 'changed file that the new bundle drops, kept on request' inst "$V2" "$H" --backup "$B" --keep-modified
[[ $(tail -n 1 "$H/.claude/skills/cycle-plan/reference/tool.sh") == local ]] || bad 'a locally changed file that the new bundle drops was deleted'; ok
H="$T/hub-both"; installed "$H"; printf 'local\n' >> "$H/.claude/agents/helper.md"; printf 'note\n' > "$H/.claude/skills/cycle-plan/reference/local-note.md"
expect 1 'BUNDLE DRIFT changed=1 missing=0 extra=1 first=agents/helper.md modified=1' 'keeping a change does not waive an unknown file' inst "$V2" "$H" --backup "$B" --keep-modified
H="$T/hub-claim"; installed "$H"; printf 'mine\n' > "$H/.claude/skills/cycle-plan/reference/added.md"
refused 'locally changed files modified=1 first=skills/cycle-plan/reference/added.md; pass --keep-modified' 'local file at a new bundle path' "$H" inst "$V2" "$H" --backup "$B"
expect 0 'BUNDLE DRIFT changed=1 missing=0 extra=0 first=skills/cycle-plan/reference/added.md modified=1' 'local file at a new bundle path kept' inst "$V2" "$H" --backup "$B" --keep-modified
[[ $(< "$H/.claude/skills/cycle-plan/reference/added.md") == mine ]] || bad 'a local file at a new bundle path was overwritten'; ok
H="$T/hub-extra"; installed "$H"; printf 'note\n' > "$H/.claude/skills/cycle-plan/reference/local-note.md"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=skills/cycle-plan/reference/local-note.md' 'unknown file in a bundle directory' inst "$V2" "$H" --backup "$B"
[[ $(< "$H/.claude/skills/cycle-plan/reference/local-note.md") == note && $(< "$H/.claude/skills/cycle-plan/reference/notes.md") == 'notes two' ]] || bad 'an unknown file did not survive the upgrade'; ok
H="$T/hub-keepdir"; installed "$H"; printf 'note\n' > "$H/.claude/skills/cycle-plan/reference/old/local-note.md"
expect 1 'BUNDLE DRIFT changed=0 missing=0 extra=1 first=skills/cycle-plan/reference/old/local-note.md' 'unknown file in a directory the bundle leaves' inst "$V2" "$H" --backup "$B"
[[ -f "$H/.claude/skills/cycle-plan/reference/old/local-note.md" && ! -e "$H/.claude/skills/cycle-plan/reference/old/only.md" ]] || bad 'a directory holding an unknown file was removed'; ok
H="$T/hub-dir"; installed "$H"; rm "$H/.claude/skills/cycle-plan/reference/notes.md"; mkdir "$H/.claude/skills/cycle-plan/reference/notes.md"
refused 'non-file at manifest path' 'directory where a bundle file was' "$H" inst "$V2" "$H" --backup "$B"
H="$T/hub-dir2"; installed "$H"; mkdir "$H/.claude/skills/cycle-plan/reference/added.md"
refused 'non-file at install path' 'directory where a new bundle file goes' "$H" inst "$V2" "$H" --backup "$B"
H="$T/hub-symlink"; installed "$H"; mv "$H/.claude/agents" "$T/agents-moved"; ln -s "$T/agents-moved" "$H/.claude/agents"
refused 'symlink in bundle path' 'symlinked directory in the hub' "$H" inst "$V2" "$H" --backup "$B"
H="$T/hub-gone"; installed "$H"; rm "$H/.claude/skills/cycle-plan/reference/notes.md"
expect 0 "$OK8 extra=0 modified=0" 'a bundle file deleted locally is restored' inst "$V2" "$H" --backup "$B"

# --- Installer: read-only files and directories in the hub ---
# A copy keeps the mode of its source, so a source file of mode 444 installs as one, and the
# owner of a hub may make any installed file read-only. Neither may stop the next upgrade.
R1="$T/r1"; copy "$V1" "$R1"; chmod 444 "$R1/skills/cycle-plan/reference/notes.md"
H="$T/hub-ro"; new_hub "$H"; N="$H/.claude/skills/cycle-plan/reference/notes.md"
BR="$T/backup-ro"; NB="$T/backup-none"
expect 0 "$OK9 extra=0 modified=0" 'fresh install of a read-only source file' inst "$R1" "$H"
[[ $(stat -c %a "$N") == 444 ]] || bad 'a read-only source file was not installed read-only'; ok
expect 0 "$OK9 extra=0 modified=0" 'reinstall over a read-only file' inst "$R1" "$H" --backup "$BR"
[[ $(stat -c %a "$N") == 444 && $(< "$N") == 'notes one' ]] || bad 'reinstall over a read-only file changed its mode or contents'; ok
expect 0 "$OK8 extra=0 modified=0" 'upgrade over a read-only file' inst "$V2" "$H" --backup "$BR"
[[ $(stat -c %a "$N") == 644 && $(< "$N") == 'notes two' ]] || bad 'a read-only file did not get the new contents and the mode of its source'; ok
tars=("$BR"/bundle-backup-*.tar)
[[ ${#tars[@]} == 2 && $(tar -xOf "${tars[1]}" skills/cycle-plan/reference/notes.md) == 'notes one' ]] || bad 'backups of the read-only file'; ok
H="$T/hub-ro-all"; installed "$H"; find "$H/.claude" -type f -exec chmod a-w {} +
expect 0 "$OK8 extra=0 modified=0" 'upgrade of a hub whose files are all read-only' inst "$V2" "$H" --backup "$BR"
[[ -z "$(find "$H/.claude" -type f ! -perm -u+w)" ]] || bad 'an upgraded file kept the read-only mode of the file it replaced'; ok
# A file that can be written is rewritten in place, as it always was: a second name for it
# (or a mount of that one file) sees the new contents.
H="$T/hub-two-names"; installed "$H"; ln "$H/.claude/skills/cycle-plan/reference/notes.md" "$T/notes-second-name"
expect 0 "$OK8 extra=0 modified=0" 'upgrade of a file that has a second name' inst "$V2" "$H" --backup "$BR"
[[ $(< "$T/notes-second-name") == 'notes two' && $(stat -c %h "$T/notes-second-name") == 2 ]] || bad 'a writable file was replaced, not rewritten in place'; ok
# A file where a directory is needed stops the install before anything is written. Version one
# without its old/ directory is installed first, so version one then adds old/only.md.
VN="$T/vn"; copy "$V1" "$VN"; rm -r "$VN/skills/cycle-plan/reference/old"; rewrite "$VN"
H="$T/hub-blocked"; new_hub "$H"; inst "$VN" "$H" > /dev/null
printf 'in the way\n' > "$H/.claude/skills/cycle-plan/reference/old"; chmod 755 "$H/.claude/skills/cycle-plan/reference/old"
refused 'bundle directory is not a directory' 'file where a new directory is needed' "$H" inst "$V1" "$H" --backup "$NB"
# A file the upgrade removes can give way to a directory.
VD="$T/vd"; copy "$V1" "$VD"; OLD=skills/cycle-plan/reference/old/only.md
rm "$VD/$OLD"; mkdir -p "$VD/$OLD/sub"
printf 'direct\n' > "$VD/$OLD/new.md"; printf 'nested\n' > "$VD/$OLD/sub/new.md"; rewrite "$VD"
H="$T/hub-file-dir"; installed "$H"
expect 0 'BUNDLE OK 10 files manifest=[0-9a-f]* extra=0 modified=0' 'file becomes a directory' inst "$VD" "$H" --backup "$T/backup-file-dir"
[[ $(< "$H/.claude/$OLD/new.md") == direct && $(< "$H/.claude/$OLD/sub/new.md") == nested ]] || bad 'files under the new directory'; ok
[[ $(tar -xOf "$T/backup-file-dir"/bundle-backup-*.tar "$OLD") == only ]] || bad 'backup of the file that became a directory'; ok
installed "$H"; printf 'mine\n' > "$H/.claude/$OLD"
refused 'bundle directory is not a directory' 'kept file where a new directory is needed' "$H" inst "$VD" "$H" --backup "$NB" --keep-modified
# Removing a file, adding one, or replacing a read-only one takes write access to its directory.
# Without it the upgrade is refused before anything is written, the backup included. File modes
# do not hold root, so these cases need an ordinary user.
if [[ $(id -u) != 0 ]]; then
  H="$T/hub-ro-file-dir"; installed "$H"; chmod 555 "$H/.claude/${OLD%/*}"
  refused "destination is not writable: $OLD" 'file becomes a directory in a read-only directory' "$H" inst "$VD" "$H" --backup "$NB"
  chmod 755 "$H/.claude/${OLD%/*}"
  H="$T/hub-ro-drop"; installed "$H"; chmod 555 "$H/.claude/skills/cycle-plan/reference/old"
  refused 'destination is not writable: skills/cycle-plan/reference/old/only.md' 'dropped file in a read-only directory' "$H" inst "$V2" "$H" --backup "$NB"
  chmod 755 "$H/.claude/skills/cycle-plan/reference/old"
  expect 0 "$OK8 extra=0 modified=0" 'the same upgrade once the directory is writable' inst "$V2" "$H" --backup "$BR"
  H="$T/hub-ro-add"; installed "$H"; chmod 555 "$H/.claude/skills/cycle-plan/reference"
  refused 'destination is not writable: skills/cycle-plan/reference/added.md' 'new file in a read-only directory' "$H" inst "$V2" "$H" --backup "$NB"
  chmod 755 "$H/.claude/skills/cycle-plan/reference"
  H="$T/hub-ro-file"; installed "$H"; chmod 444 "$H/.claude/agents/helper.md"; chmod 555 "$H/.claude/agents"
  refused 'destination is not writable: agents/helper.md' 'read-only file in a read-only directory' "$H" inst "$V1" "$H" --backup "$NB"
  # A file that can be written is rewritten in place, which does not take its directory.
  chmod 644 "$H/.claude/agents/helper.md"; mode=$(stat -c %a "$H/.claude/agents")
  expect 0 "$OK9 extra=0 modified=0" 'writable file in a read-only directory' inst "$V1" "$H" --backup "$BR"
  [[ $(stat -c %a "$H/.claude/agents") == "$mode" ]] || bad 'the installer changed the mode of a directory'; ok
  chmod 755 "$H/.claude/agents"
  H="$T/hub-ro-manifest"; installed "$H"; chmod 444 "$H/.claude/$REF/bundle_manifest.sha256"; chmod 555 "$H/.claude/$REF"
  refused "destination is not writable: $REF/bundle_manifest.sha256" 'read-only manifest in a read-only directory' "$H" inst "$V1" "$H" --backup "$NB"
  chmod 755 "$H/.claude/$REF"
  H="$T/hub-ro-newdir"; new_hub "$H"; inst "$VN" "$H" > /dev/null; chmod 555 "$H/.claude/skills/cycle-plan/reference"
  refused 'destination is not writable: skills/cycle-plan/reference/old/only.md' 'new directory under a read-only directory' "$H" inst "$V1" "$H" --backup "$NB"
  chmod 755 "$H/.claude/skills/cycle-plan/reference"
  H="$T/hub-ro-fresh"; new_hub "$H"; chmod 555 "$H"
  refused 'destination is not writable: agents/helper.md' 'fresh install into a read-only hub' "$H" inst "$V1" "$H"
  chmod 755 "$H"
  # Removing a file takes the right to write and search its directory, not the right to list it.
  H="$T/hub-ro-nolist"; installed "$H"; chmod 300 "$H/.claude/skills/cycle-plan/reference/old"
  expect 0 "$OK8 extra=0 modified=0" 'dropped file in a directory that cannot be listed' inst "$V2" "$H" --backup "$BR"
  # A local change is named first. Keeping it does not waive the directory, and no option does.
  H="$T/hub-ro-order"; installed "$H"; printf 'local\n' >> "$H/.claude/agents/helper.md"; chmod 555 "$H/.claude/skills/cycle-plan/reference/old"
  refused 'locally changed files modified=1 first=agents/helper.md; pass --keep-modified' 'a local change is named before a read-only directory' "$H" inst "$V2" "$H" --backup "$NB"
  refused 'destination is not writable: skills/cycle-plan/reference/old/only.md' 'keeping a local change does not waive a read-only directory' "$H" inst "$V2" "$H" --backup "$NB" --keep-modified
  chmod 755 "$H/.claude/skills/cycle-plan/reference/old"
  H="$T/hub-ro-options"; installed "$H"; rm "$H/.claude/$REF/bundle_manifest.sha256" "$H/.claude/$LIST"
  check --write --legacy --manifest "$T/legacy-ro.sha256" "$H/.claude" > /dev/null
  printf 'local\n' >> "$H/.claude/agents/helper.md"; chmod 555 "$H/.claude/skills/cycle-plan/reference/old"
  refused 'destination is not writable: skills/cycle-plan/reference/old/only.md' 'read-only directory with every option given' "$H" inst "$V2" "$H" --backup "$NB" --mode upgrade --legacy-manifest "$T/legacy-ro.sha256" --keep-modified --dirty-ok
  chmod 755 "$H/.claude/skills/cycle-plan/reference/old"
  # A file that is kept is neither written nor removed, so its directory is not asked for.
  H="$T/hub-ro-kept"; installed "$H"; printf 'local\n' >> "$H/.claude/agents/helper.md"; printf 'local\n' >> "$H/.claude/skills/cycle-plan/reference/old/only.md"
  chmod 444 "$H/.claude/agents/helper.md"; chmod 555 "$H/.claude/agents" "$H/.claude/skills/cycle-plan/reference/old"
  expect 0 'BUNDLE DRIFT changed=1 missing=0 extra=1 first=agents/helper.md modified=2' 'kept files in read-only directories' inst "$V2" "$H" --backup "$BR" --keep-modified
  [[ $(tail -n 1 "$H/.claude/agents/helper.md") == local && $(tail -n 1 "$H/.claude/skills/cycle-plan/reference/old/only.md") == local ]] || bad 'a kept file in a read-only directory was changed'; ok
  chmod 755 "$H/.claude/agents" "$H/.claude/skills/cycle-plan/reference/old"
  [[ ! -e "$NB" ]] || bad 'a refused upgrade made a backup'; ok
else
  [[ ! -e "$NB" ]] || bad 'a refused upgrade made a backup'; ok
  printf 'SKIP  read-only directory cases (running as root)\n'
fi

# --- Installer: a hub that is a Git repository needs no backup, but must be clean ---
G="$T/hub-git"; new_hub "$G"; git -C "$G" init -q
commit() { git -C "$G" add -A; git -C "$G" -c user.name=fixture -c user.email=fixture@example.invalid commit -q -m "$1"; }
expect 0 "$OK9 extra=0 modified=0" 'fresh install into a Git hub' inst "$V1" "$G"
refused 'dirty destination; pass --dirty-ok' 'uncommitted .claude' "$G" inst "$V2" "$G"
refused 'dirty destination; pass --dirty-ok' 'uncommitted .claude, keeping local changes' "$G" inst "$V2" "$G" --keep-modified
commit 'bundle one'
# Uncommitted work outside .claude is not the installer's business.
printf 'work in progress\n' > "$G/outside.txt"
expect 0 "$OK8 extra=0 modified=0" 'upgrade of a clean Git hub' inst "$V2" "$G"
[[ -n "$(git -C "$G" status --porcelain -- .claude)" && -z "$(find "$G" -name 'bundle-backup-*')" ]] || bad 'Git hub upgrade state'; ok
expect 0 "$OK9 extra=0 modified=0" 'dirty Git hub on request' inst "$V1" "$G" --dirty-ok --backup "$T/backup-git"
[[ -f "$G/.claude/skills/cycle-plan/reference/tool.sh" ]] || bad 'the downgrade did not restore a file'; ok
tars=("$T/backup-git"/bundle-backup-*.tar)
[[ ${#tars[@]} == 1 && -f "${tars[0]}" ]] || bad 'a backup asked for in a Git hub was not made'; ok
if [[ $(id -u) != 0 ]]; then
  # A directory that cannot be written refuses the upgrade of a Git hub as well. Git does not
  # record either mode change, so the hub is clean; its .git is left out of the comparison,
  # because reading the status may refresh the index.
  G="$T/hub-git-ro"; new_hub "$G"; git -C "$G" init -q; inst "$V1" "$G" > /dev/null; commit 'bundle one'
  chmod 444 "$G/.claude/agents/helper.md"; chmod 555 "$G/.claude/agents"
  refused 'destination is not writable: agents/helper.md' 'read-only directory in a Git hub' "$G/.claude" inst "$V2" "$G"
  chmod 755 "$G/.claude/agents"
fi

# --- Installer: retired skills (stubs) and unversioned installs ---
# A stub replaces a retired skill with a short pointer; its list is written by hand.
VS="$T/vs"; copy "$V1" "$VS"; mkdir -p "$VS/stubs/old-skill"
printf -- '---\nname: old-skill\ndescription: Retired.\n---\nUse cycle-plan.\n' > "$VS/stubs/old-skill/SKILL.md"
stub_hash=$(sha256sum < "$VS/stubs/old-skill/SKILL.md")
printf '%s  stubs/old-skill/SKILL.md\n' "${stub_hash%% *}" > "$VS/$REF/bundle_stubs.sha256"
rewrite "$VS"
OK10='BUNDLE OK 10 files manifest=[0-9a-f]*'
expect 0 "$OK10 lint=0 budget=OK" 'source with a stub verifies' check --lint --budget "$VS"
H="$T/hub-stub"; new_hub "$H"
expect 0 "$OK10 extra=0 modified=0" 'fresh install with a stub' inst "$VS" "$H"
cmp -s "$H/.claude/skills/old-skill/SKILL.md" "$VS/stubs/old-skill/SKILL.md" && [[ ! -e "$H/.claude/stubs" ]] || bad 'the stub was not installed as a skill'; ok
expect 0 "$OK10" 'an installed stub verifies' check "$H/.claude"
H2="$T/hub-stub-changed"; new_hub "$H2"; inst "$VS" "$H2" > /dev/null; printf 'local\n' >> "$H2/.claude/skills/old-skill/SKILL.md"
refused 'locally changed files modified=1 first=skills/old-skill/SKILL.md; pass --keep-modified' 'locally changed stub that the new bundle drops' "$H2" inst "$V1" "$H2" --backup "$B"
H2="$T/hub-stub-note"; new_hub "$H2"; inst "$VS" "$H2" > /dev/null; printf 'note\n' > "$H2/.claude/skills/old-skill/local-note.md"
expect 0 "$OK9 extra=1 modified=0" 'unknown file in a directory the new bundle no longer owns' inst "$V1" "$H2" --backup "$B"
[[ $(< "$H2/.claude/skills/old-skill/local-note.md") == note && ! -e "$H2/.claude/skills/old-skill/SKILL.md" ]] || bad 'the unknown file beside a dropped stub'; ok
expect 0 "$OK9 extra=0 modified=0" 'upgrade to a bundle without the stub' inst "$V1" "$H" --backup "$B"
[[ ! -e "$H/.claude/skills/old-skill" && ! -e "$H/.claude/$REF/bundle_stubs.sha256" ]] || bad 'a dropped stub was left behind'; ok
copy "$VS" "$M"; printf 'changed\n' >> "$M/stubs/old-skill/SKILL.md"
new_hub "$T/hub-stub2"
refused 'source bundle drift' 'stub changed after its list' "$T/hub-stub2" inst "$M" "$T/hub-stub2"
copy "$VS" "$M"; mkdir -p "$M/stubs/cycle-plan"; cp "$M/skills/cycle-plan/SKILL.md" "$M/stubs/cycle-plan/SKILL.md"
plan_hash=$(sha256sum < "$M/stubs/cycle-plan/SKILL.md")
printf '%s  stubs/cycle-plan/SKILL.md\n' "${plan_hash%% *}" >> "$M/$REF/bundle_stubs.sha256"
refused 'stub overlaps active manifest' 'stub for a skill the manifest still lists' "$T/hub-stub2" inst "$M" "$T/hub-stub2"
# An install made before manifests existed is upgraded from a manifest of what is there.
H="$T/hub-legacy"; installed "$H"; rm "$H/.claude/$REF/bundle_manifest.sha256" "$H/.claude/$LIST"
expect 0 'BUNDLE OK 8 files manifest=[0-9a-f]*' 'manifest of an unversioned install' check --write --legacy --manifest "$T/legacy.sha256" "$H/.claude"
refused 'unversioned destination; pass --legacy-manifest <path>' 'unversioned install' "$H" inst "$V2" "$H" --backup "$B"
refused 'unversioned destination; pass --legacy-manifest <path>' 'legacy manifest without upgrade mode' "$H" inst "$V2" "$H" --backup "$B" --legacy-manifest "$T/legacy.sha256"
expect 0 "$OK8 extra=0 modified=0" 'upgrade of an unversioned install' inst "$V2" "$H" --backup "$B" --mode upgrade --legacy-manifest "$T/legacy.sha256"
[[ $(< "$H/.claude/skills/cycle-plan/reference/notes.md") == 'notes two' && ! -e "$H/.claude/skills/cycle-plan/reference/tool.sh" ]] || bad 'legacy upgrade result'; ok

printf 'ALL GREEN %s checks\n' "$count"
