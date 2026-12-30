# Hub-supplied protected-read denylist

The active policy is the explicit `READ_POLICY` path resolved from the selected
hub profile under [hub-context.md](../../cycle-plan/reference/hub-context.md).
Read that policy and inline applicable rows into each prompt. The reusable
skill carries no hub's instantiated policy, exceptions or historical hashes.
Missing policy is a setup failure, never an empty permission boundary.

This reference name remains as a navigation point for earlier callers; the
actual authoritative path and hash must be frozen in the cycle context.

A profile that enables the local inference lane (hub-profile-template.md `Local inference`) states in its own read policy which credential path the profile-named local inference client may read in memory at call time; the agent and every model lane remain denied that path, and the bundle's wrapper launches the client with its credential variables unset.
