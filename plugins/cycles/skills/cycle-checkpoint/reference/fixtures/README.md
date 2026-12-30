# Checkpoint fixtures

fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding

| Fixture | sha256 | Label |
|---|---|---|
| full_payload.json | 0afe8d2383a317b1841343b0f47dc706ca81ee7a729cdb0ffa5f5a4aa1c0a5ed | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| oversize_payload.json | 1b0aa5d6da9f562002cea5c4a2a26cccf4ddf55011f4d32831803f106899d5eb | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-notes.md | 5a6b2b8b49ba7f7ebded9a587be80cbb7c9915b66799f1d1873cae5f020669c8 | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-profile.md | a6b9a9b1bc1f850b4a5534e391f67e9a6c98d9b3a8a471455fe4984bb569155a | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-resume.original.md | 0bfddeb1e8027ac3235b6de772146175e04fa001bf5ec9a946724157232507cf | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |
| phase2b-resume.template.md | 4a888453f27ab49b563e72cfa0ef9889c9926648fd53e654143c0b708b85e424 | fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding |

The live-derived fixtures carry no workspace identity: the source hub, its
scratch parent, host home and repository names were replaced with the neutral
`LAB` / `lab-*` / `/home/owner` / `OtherCo` tokens (same byte lengths, so the
15-line / 160-byte RESUME caps are exercised exactly as recorded). Commit
hashes, task IDs and rulings are retained as normalisation evidence.

`run_checkpoint_corpus.sh` substitutes the literal constants `FX_PROFILE_SHA` (`aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`), `FX_INVENTORY_SHA` (`bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb`) and `FX_HEAD` (`0123456789abcdef0123456789abcdef01234567`), plus the fixture root prefix, with temporary evidence.
