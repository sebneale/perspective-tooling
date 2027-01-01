# Explicit run capture provenance

Source: docs/audits/2026-12-05_explicit_run_capture_record.md. Capture kit a69d3bc4a17cb0407bc4780da0ad160e07bdf623, modelrouter 0.23.0, Codex 0.174.0.

2026-12-19: The primary pin moved to gpt-6.3-astra. The production configuration table now uses twelve Codex 0.178.0 cells with codex-run/2 at router 0.26.0. Historical replay uses the original 0.23.0 table and the 0.23.0 captures below. The corpus derives current requests, receipts and result lines for production trust checks.

Capture directory: `/home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-05_cycles_issue65_research_via_modelrouter_run_implementation_plan_execution/capture_b`. SHA256SUMS: ec919bb855c76c3b6e8996bd3403299348010d4cc163e98bf2ce0d1a16c2a0a5.

pathmap.json: 5b0c30e809ca9b4c16a73defe30c8a2ffc501c2ec72490bd2db6dd30e7fb021e. The logical artifact root is /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-05_cycles_issue65_research_via_modelrouter_run_implementation_plan_execution/capture_b/artifacts. The table maps paths relative to the capture directory onto fixture files.

Overlay: C01, C04, K1, O3. All other rows used nomodel isolation. The workdir is /home/dev/projects/cycle-skills for C01, C04 and K1, capture-relative workdir for N2, N4, N5 and N6, and absent elsewhere. The state directory is state except for N6, which used n6/state.

The harness writes <id>_run_procexit.json with source capture-kit from router.exit. The separate run exit file carries the child exit. K1 shows the router is stricter than R-4(b) for a dropped service tier. The throwaway approvals digest is 5f047427cd94c18682559685384cf0c9e72441fcfcf80775c3e669cf4a7512cf.

2026-12-31, cycles 2.11.1: In the paths, the user name of the capture host is replaced by the made-up name `dev`, which has the same length. The byte counts are unchanged. Every SHA-256 that depends on a changed path is recalculated: the `argv_sha256` and the digest of each receipt, the receipt digest in each result line, the pathmap and the table below. The tables below give the digests of the shipped files. The digests of the captured originals are in this file as released with cycles 2.11.0 (tag `cycles/v2.11.0`). The source record named above gives only some of them, and the digest of the capture's SHA256SUMS. The hash-only evidence and `run_configs_0.23.0.json` still name originals.

| Source | Fixture | Bytes | SHA-256 |
|---|---|---:|---|
| inputs/prompt49.md | prompt49.md | 74 | 9149746ceec364812de72f27290d530015735cf45099ec21b91b469e0d485dc8 |
| explicit/run-approvals.toml | run-approvals_throwaway_0.23.0.toml | 538 | 5f047427cd94c18682559685384cf0c9e72441fcfcf80775c3e669cf4a7512cf |
| artifacts/rows/C01/router.stdout | c01/router.stdout | 619 | be724c5dbc5f0a93951c1e0d25a48ec4dcda715b1ad0f3fc957516b4ff753c82 |
| artifacts/rows/C01/router.exit | c01/router.exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/rows/C01/router.argv | c01/router.argv | 1434 | 9e67f8380970bbb1373a67ffdbd0bd787ae941aff388c493d572f1d29727491a |
| artifacts/run/c01_receipt.json | c01/c01_receipt.json | 2894 | e3ad951ec0b7c08ccabd9caa9d47ad88647c92f38bb2958830ca8c3e73790699 |
| artifacts/run/c01_receipt.json.run | c01/c01_receipt.json.run | 310 | 3a38b6f4d432b6d58d5d3358bb3c66e85b51bf74931a8791c3c7eed3fdec02e1 |
| artifacts/run/c01_report.md | c01/c01_report.md | 2 | 0e17daca5f3e175f448bacace3bc0da47d0655a74c8dd0dc497a3afbdad95f1f |
| artifacts/run/c01_exit | c01/c01_exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/run/c01_stdout.log | c01/c01_stdout.log | 364 | 67771c994c176ad4c4a08398ffeed6cb8c7dd6068b2372c47f32e8da0a0d4a22 |
| artifacts/rows/C04/router.stdout | c04/router.stdout | 616 | d3e02106dc2515b9b365053bdb1c6a13417db642677fcd99d7c9bf4584be70ad |
| artifacts/rows/C04/router.exit | c04/router.exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/rows/C04/router.argv | c04/router.argv | 1431 | 00925a69d54266e083fa09666c8dd871270a905baadf597131d536f5432886d3 |
| artifacts/run/c04_receipt.json | c04/c04_receipt.json | 2885 | 8945296d03a3796f48b5ae80cdd1f44acfc473355d437ba0c717ace99ef44d58 |
| artifacts/run/c04_receipt.json.run | c04/c04_receipt.json.run | 310 | 5a868d5e90b504ea880be05133690c126a7c4cef7ce305d0a942508a188335c0 |
| artifacts/run/c04_report.md | c04/c04_report.md | 2 | 0e17daca5f3e175f448bacace3bc0da47d0655a74c8dd0dc497a3afbdad95f1f |
| artifacts/run/c04_exit | c04/c04_exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/run/c04_stdout.log | c04/c04_stdout.log | 361 | 3c781419fe18525ca7d808b6a477ef4edfc575cc5d14d23b37d8475867e6df3c |
| artifacts/rows/K1/router.stdout | k1/router.stdout | 621 | 3a275801ead8a003ff05c40cd2bb072e7d8804c13e357cf0cdfb556e56dcd272 |
| artifacts/rows/K1/router.exit | k1/router.exit | 2 | f0b5c2c2211c8d67ed15e75e656c7862d086e9245420892a7de62cd9ec582a06 |
| artifacts/rows/K1/router.argv | k1/router.argv | 1434 | 70db068fcf5f5dc08d8d07499d3c8ca1893ccf84fddb9a71156854b9742a0507 |
| artifacts/run/k1_receipt.json | k1/k1_receipt.json | 2950 | 60818d4731374ec048a1118500541bfe7f44a9241acee0ff4de77e84d98d81ab |
| artifacts/run/k1_receipt.json.run | k1/k1_receipt.json.run | 309 | 937e01770468b1862f0155bde9e343ace1f06a935efe68e0e654d1b7148a1604 |
| artifacts/run/k1_report.md | k1/k1_report.md | 2 | 0e17daca5f3e175f448bacace3bc0da47d0655a74c8dd0dc497a3afbdad95f1f |
| artifacts/run/k1_exit | k1/k1_exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/run/k1_stdout.log | k1/k1_stdout.log | 504 | c1e475070a7b22bc47912d2b7f72fc9899c29152fb1c95c26ac2e0598f5d1d87 |
| artifacts/rows/N1/router.stdout | n1/router.stdout | 306 | e19d03d786d848975f414e3fab03cb1aa6e3dc949ab9788c2f08e881103f6793 |
| artifacts/rows/N1/router.exit | n1/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N1/router.argv | n1/router.argv | 83 | 7606c214eb60dc72645d5ddad8a848505cddb0576d777a0edbde4bbd4866c34c |
| artifacts/rows/N2/router.stdout | n2/router.stdout | 424 | 59f7bfea505fe065301170f8983e7b225a4d4bb2effd6dc183a3f040fa95d98a |
| artifacts/rows/N2/router.exit | n2/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N2/router.argv | n2/router.argv | 1568 | bf668596e178ceaa18fd3670df3cc90a59c175df00930b34fc0e8bd557c2cbe9 |
| artifacts/run/n2_receipt.json | n2/n2_receipt.json | 1331 | d079ef048a6b039beb357e9d4f498f0d1b2550e983a3bb90155b07b41a1c2e23 |
| artifacts/run/n2_receipt.json.run | n2/n2_receipt.json.run | 304 | 8b2a2f44c71c006f0b24f0bdd48f0e734d759a8996e0c5bbf8c60c2cee183246 |
| artifacts/rows/N3/router.stdout | n3/router.stdout | 327 | 1e4a1900399d958c9d0ec6e8d6d5a0cb19bcb45058fe3f43e857c85a6e3741f1 |
| artifacts/rows/N3/router.exit | n3/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N3/router.argv | n3/router.argv | 1326 | 16e03aaf327e5fa9e72346c836423db274d09f63fd38844827277c4dd49a3fb7 |
| artifacts/rows/N4/router.stdout | n4/router.stdout | 331 | 02d932b89a64643dd96911ff7ec8d3ec1d2844227e03e7bd10c3124c97e59823 |
| artifacts/rows/N4/router.exit | n4/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N4/router.argv | n4/router.argv | 1501 | c36e2a8d3d47177d89c0fd9ee67b1ec0be15acefcedce8f6a86fbef86071cb48 |
| artifacts/rows/N5/router.stdout | n5/router.stdout | 332 | 7749bfa9ec3a9f4439f0426dd39a9eb12c17877a56d15cf78b6250d402f99cb9 |
| artifacts/rows/N5/router.exit | n5/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N5/router.argv | n5/router.argv | 1561 | 7bbc39a194f50fc950afb86e1c4ffe07e7fcb3a6b510156c00afa7e51417afbc |
| artifacts/rows/N6/router.stdout | n6/router.stdout | 321 | 50a8e54c03417534444e928e24140a6f36cae6680bd8aac3f98455ed0f103e90 |
| artifacts/rows/N6/router.exit | n6/router.exit | 2 | 53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3 |
| artifacts/rows/N6/router.argv | n6/router.argv | 1568 | af8722a292723477c92cd79483f92b56e21df990c541bc9ce1098f4d6aa90f25 |
| artifacts/rows/O1/router.stdout | o1/router.stdout | 391 | 10fdf57ea2f826f06b8ee96dec0003c6771f3e34654f967754ba7785d710b908 |
| artifacts/rows/O1/router.exit | o1/router.exit | 3 | f14b4987904bcb5814e4459a057ed4d20f58a633152288a761214dcd28780b56 |
| artifacts/rows/O1/router.argv | o1/router.argv | 475 | 11ee904ed7dfafae084fcb3a8c969ed9188c50980f8aeb3f305ed2fe53ec8f26 |
| artifacts/rows/O2/router.stdout | o2/router.stdout | 440 | 3f6c3de23ec318952ff27ca1a1eb169d825314e3c0a8078e8254036dd8515ae6 |
| artifacts/rows/O2/router.exit | o2/router.exit | 3 | 6e2ae11dad0616f66bbb2b6e6556f580bb987fd911d7132aa6bee2bfc7cc7b52 |
| artifacts/rows/O2/router.argv | o2/router.argv | 468 | 14e0041e67559025385d22b921800358f974acd0d616de9a91edd419df99128d |
| artifacts/rows/O3/router.stdout | o3/router.stdout | 760 | aa352f4c05082a367aa13a90019b771887f726e67b83497d8281baae982069e0 |
| artifacts/rows/O3/router.exit | o3/router.exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/rows/O3/router.argv | o3/router.argv | 475 | 473e3ba74bb30e0baeb3b24489f257ddb4ec73c4fcccf983c39c3a71eefbc376 |
| artifacts/rows/O4/router.stdout | o4/router.stdout | 760 | aa352f4c05082a367aa13a90019b771887f726e67b83497d8281baae982069e0 |
| artifacts/rows/O4/router.exit | o4/router.exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/rows/O4/router.argv | o4/router.argv | 469 | 5185dbb550d0361e9436bfc8134e71d431297492b4ad6cc535ac2c6d56115c78 |
| artifacts/rows/O5/router.stdout | o5/router.stdout | 760 | aa352f4c05082a367aa13a90019b771887f726e67b83497d8281baae982069e0 |
| artifacts/rows/O5/router.exit | o5/router.exit | 2 | 9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa |
| artifacts/rows/O5/router.argv | o5/router.argv | 475 | a6d613cf992f8f88137598866dd3c04c7eec2cf0b33efe301a68762595558990 |

## Hash-only evidence

N5’s existing receipt target was planted by the kit. N5 reported a null receipt.

| Source | Bytes | SHA-256 |
|---|---:|---|
| artifacts/rows/C01/router.stderr | 118 | 28336584f703c28dca94123becddec586e2d586540bbfe86510b0c9d12b01ab4 |
| artifacts/rows/C01/router.transcript | 2856 | ef59d7d5666f71bcd25581aaa7b5e1bd970d247eac7c05b466fb924c1189ed67 |
| artifacts/rows/C04/router.stderr | 118 | ee2a08f1cee95fe9b6bea679bf1664b870787031e7971fa24d2bc64b962f05e5 |
| artifacts/rows/C04/router.transcript | 2850 | eae2c14f6ad3ebf8860dc3e1c7765b25381c98fcefc26aedc8c46b4ad9296b63 |
| artifacts/rows/K1/router.stderr | 113 | bec296e591d614594a491a589e466f82a198c4693ceb00570ad009c96bef980b |
| artifacts/rows/K1/router.transcript | 2853 | e02114e3b7d4d0c5011a16d9aeefd514404ff75526ed5e833e680c20784a65e1 |
| artifacts/rows/N1/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N1/router.transcript | 1074 | c6fe18d8d3695962290d729489bc29e52896dc42ca676183f3487e78460bb542 |
| artifacts/rows/N2/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N2/router.transcript | 2677 | 1e419135477930b622c0dd047f0225bf879de4a9af05910d44fc63aa2aaec7fe |
| artifacts/rows/N3/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N3/router.transcript | 2338 | cd726bee834ecb5a97dca1881f885dd2ba101672758e17e5cf62fe0831bae07b |
| artifacts/rows/N4/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N4/router.transcript | 2517 | 91cc1e58748ee84dfb5de3d95e10ed5301fed204c48afcd5edee853b91c83051 |
| artifacts/rows/N5/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N5/router.transcript | 2578 | 627c69a67533e94f39cf002fc103c44d034aa032de81a21493f780a96c06987e |
| artifacts/rows/N6/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/N6/router.transcript | 2577 | 782a6bb03654327d9a472f145e5bfaf76f06ed331079e4a0ed6047844592309c |
| artifacts/rows/O1/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/O1/router.transcript | 1552 | 3c93ae5769f19745cea9ae6dc87899ecb9647d5db4d80910dcb2b99e14a5f329 |
| artifacts/rows/O2/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/O2/router.transcript | 1594 | bd687dd07994ef0a279d3ce166c7f04d6ce1e690c73587b8680d84c744a46095 |
| artifacts/rows/O3/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/O3/router.transcript | 1920 | e37ac64052b9be539ddd21b5bdff39217772aae14790384c3e39432017e63160 |
| artifacts/rows/O4/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/O4/router.transcript | 1914 | 040c6d9c8c26512097bfb1d544e9e3a54b5679701f0be41ab375bd634d7bb537 |
| artifacts/rows/O5/router.stderr | 0 | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| artifacts/rows/O5/router.transcript | 1920 | 1376bc206ccdd47a17c6c316c03a21cfb50ab010f9b45e71e95313bfa420d7e4 |
| artifacts/run/n5_receipt.json | 3 | ca3d163bab055381827226140568f3bef7eaac187cebd76878e0b63e9e442356 |

## Use under cycles 2.0.2 (derived, not captured)

These captures are modelrouter 0.23.0 output. Apart from the replaced user name (2026-12-31, above) they stay byte-identical. From cycles 2.0.2 the launch list is 0.24.1 alone.

- The real replays (`X-REAL-*`) verify the shipped captures with their capture version passed to the verifier as a test
  parameter. `X-REAL-DROPPED-0230` replays C01 under the release list and requires `drift`.
- The offline routers (`fixtures/explicit/stub_router.py`, `fixtures/research/stub_router.py`) build each launch receipt and
  result line from the C01 capture and overwrite `modelrouter_version` with the version the same stub reports for
  `--version` (0.24.1 in cycles 2.0.2). Those receipts are synthetic. No modelrouter 0.24.1 capture ships here.

## Use after the 0.24.1 drop (derived, not captured)

The cycles 2.2.0 bundle manifest has SHA-256
`462ef99403ba65f9dc3474584cefb580afc1eb6630acaa8295c578fa49b87324`.
The fixture table `run_configs_0.23.0.json` (SHA-256
`dacc97d4ca0f1efe2ae8321ac482609521c2c67bdb34c760d217bfe4e871f853`) copies all 13 pre-drop
`codex-run/1` cells from the 2.2.0 table, including each field, digest and source.

Historical replay sets a fixture-only router floor of `0.23.0` and uses this table for the
`codex-run/1` variant. It supplies admission `{status: proved, source: fixture-0.23.0}` only for
router `0.23.0` with tool `0.174.0`. Under production rules, `X-REAL-DROPPED-0230` replays C01
and requires `drift` at step 5.

The explicit and research stubs now default to `modelrouter 0.25.0`. Their 0.25.0 receipts are
synthetic, built from the captured 0.23.0 C01 receipt.

2026-12-19: The cycles router floor is 0.26.0. The explicit and research stub routers
now default to `modelrouter 0.26.0`.
