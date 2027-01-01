# Checkpoint fixtures

fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding

| Fixture | sha256 | Label |
|---|---|---|
| full_payload.json | 0afe8d2383a317b1841343b0f47dc706ca81ee7a729cdb0ffa5f5a4aa1c0a5ed | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| oversize_payload.json | 1b0aa5d6da9f562002cea5c4a2a26cccf4ddf55011f4d32831803f106899d5eb | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-notes.md | aff386716a0f613ac8989de1b9e9c18949d9b641c0240c23319bb7ace55f3abb | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-profile.md | 62a0b8bd31f665b88e591ca83aadad5a80826e53e636dfea21307b1895fe79a5 | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-resume.original.md | d1af66c03713c4b2a9e129b33ef233f3ddb02d73103e6a1d22c1befa35b82d12 | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-resume.template.md | 729025aab34327c46d7a42d1cb297bc8edd816066d10634139167b73d1c4a0a9 | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |

The live-derived fixtures carry no workspace identity: the source hub, its
scratch parent, host home and repository names were replaced with the neutral
`LAB` / `lab-*` / `/home/owner` / `OtherCo` tokens (same byte lengths, so the
15-line / 160-byte RESUME caps are exercised exactly as recorded). Since cycles
2.11.1 the approver's name is replaced too, by `Ada` and `ADA-GATE`. Commit
hashes, task IDs and the substance of the rulings are retained as
normalisation evidence.

`run_checkpoint_corpus.sh` substitutes the literal constants `FX_PROFILE_SHA` (`aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`), `FX_INVENTORY_SHA` (`bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb`) and `FX_HEAD` (`0123456789abcdef0123456789abcdef01234567`), plus the fixture root prefix, with temporary evidence.
