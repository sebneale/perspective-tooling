# Sensitive corpus fixtures

All fixtures are invented. No real format is reproduced. Names, addresses,
identifiers and responses exist solely to exercise offline controls. Sensitive
content carries `S-CANARY-4e2b`; no real repository, registry or data is read.
The runner builds disposable policy, READ_POLICY, repository map and set files
under its temporary directory, and removes them when it finishes. Every model
and launcher invocation uses a fixture stub. Detection quality is not tested.

Agent guard cases SG-01..SG-32 live in `guard_corpus.py`; each sub-variant is
reported separately. Their briefs carry `SG-CANARY-7f3a`, and refusal checks
also exclude the invented phone number in SG-28. SG-16 diffs collector lines
23-121 against screen guard lines 23-121, allowing only slot lines 98 and 101.
Trace checks use a separate fixed-marker bash xtrace stream; ordinary stderr
must still have exactly the refusal line or be empty. SG-17 compares recursive
names, modes and hashes before and after each policy-off event.

The corpus builds policy context, briefs, lists, inventories (using the shared
verifier), certificates and register mutations. `mkreg.sh` only adds state,
checkpoint and pointer to that non-empty set; SGREG-01 proves registration
and pointer removal, and SGREG-02 proves refusals leave every file untouched.
The session argument is a safe identifier; the registry and set are absolute
paths. Registration validity means `cp_registered`, not `status --check` and
its cycle/identity directory convention. The default registry is never used.

SGP-01 copies fixed packaging-template lines 22-25 and 27 verbatim, builds
`setD` before registration, and checks leg D offline without invoking a CLI
or a model. Those exact probe briefs are the exception to the SG canary text:
they retain the template's invented `synthetic brief` text byte for byte.

SG-17-corrections checks stale hashes, absent/symlink/unreadable briefs and
subdirectories with policy off, plus unreadable policy briefs and unknown
symlinked parents. SG-context-corrections checks context links, last scratch
root authority and unreadable certificates. SGREG-03 checks physical default
aliases, descendants, long RESUME lines and rollback after a late failure.
The trace sees file command arguments; SG-static-reads statically excludes
file input redirections and hidden file-reading builtins after the parser.
SGP-01 captures registration stdout and asserts all leg D pointer predicates.
