# Plan review replay

The ten rows in manifest.tsv identify the filed audits by round, repository path and SHA-256.
Each compact review and adjudication points to its source by round and finding ID.
Attribution uses the first phase named in the heading. Leading C or M design items belong to phase 5.
Leading decision IDs and “Provisional reversal costs” belong to decisions.
Introduced is unknown because these rounds predate that token.
Supervisor closures are omitted because the audits do not record them as lines.
replay_expected.tsv was counted from attribution.tsv before rounds.py existed. Never regenerate it with rounds.py.
