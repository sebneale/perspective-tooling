# Independent spec review prompt

Start with the fenced prompt in [second-opinion-prompt.md](../../cycle-plan/reference/second-opinion-prompt.md). Apply the substitutions below, fill the fields named in [cycle-spec](../SKILL.md) and select the round blocks there. Preserve every other paragraph verbatim, including the read-only instructions, excluded-path search rules, bounded context, decision checks, closure and machine-validated output format.

1. In the opening paragraph replace “draft implementation plan” with “behavioural specification”. In the ordered context list replace “the snapshot named above” with “the spec snapshot named above and the frozen narrative at {{NARRATIVE_ABS_PATH}}”. Both are complete review objects.
2. Replace the three severity definitions with this text:

   ```text
   - BLOCKER: the stated behaviour is impossible, violates a standing constraint,
     or settles a choice reserved to the approver.
   - MAJOR: an omission, unsupported requirement or conflict changes observable
     behaviour or forces a guess about what would pass acceptance.
   - MINOR: the defect affects wording, attribution or local consistency while
     leaving the required behaviour and its acceptance decidable.
   ```

3. Replace the entire “Review dimensions” list with these questions:

   - SPEC — Is each clause clear, testable, internally consistent and free of implementation choices? Check its observable acceptance and its cited narrative passage or Open decision.
   - NARRATIVE — Does the spec say everything the narrative asks for and nothing it does not? Check coverage in both directions, including Not specified entries and provisional defaults.

4. Fill OBJECT_LABELS with SPEC then NARRATIVE. Replace the sentence beginning “Use the phase number” with: “Use a clause ID, one of the seven section names from this spec snapshot, or Not%20specified as the part (encode spaces as %20 and other bytes outside the part alphabet as uppercase %XX). Start each Claim with exactly one class word: OMISSION for missing behaviour or evidence, UNGROUNDED for an unsupported demand, or CONTRADICTION for conflicting statements. Assign one severity in the heading.” Keep the remainder of the output contract. For a later round with an empty prior_open list omit the closure table and begin with the object lines, as required by the validator's `--prior none` mode.
