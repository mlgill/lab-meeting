# Assess offline evidence

Run `lab-meeting-eval assess INPUT.json` to print a single assessment with named gates, raw counts, rates, losses, gains and the existing forecast adjustment. It needs no model or analyzer installation. This is a trusted calculator. It does not execute a suite, create mutants, infer semantic ownership or prove who produced the evidence. Keep the frozen baseline and evaluator separate from contestant text.

```json
{
  "objective": "owners",
  "forecast": 50,
  "noChange": false,
  "evidence": {
    "before": {"behavior": {"empty": true, "invalid": true}, "owners": ["header format", "footer format"]},
    "after": {"behavior": {"empty": true, "invalid": true}, "owners": ["shared format"]},
    "review": "One formatter now owns both render paths. Verified the sealed change and retained the error contract.",
    "inScope": true,
    "improved": true,
    "justified": false
  }
}
```

This yields 50 points of raw improvement, 2.5 accuracy points and 52.5 adjusted. Set evidence to null for missing observations (unscored). Malformed or mismatched evidence is rejected. For an abstention supply unchanged observations, noChange true, forecast zero, improved false and a justified review. Flags describe the independent scope, substantive improvement and abstention review.

Use nonempty maps of unique frozen IDs to booleans on both sides. All baseline behavior checks must pass. Preserve every previously true ID even if the overall rate increases. Freeze behavior comparisons including errors, identity, order, and the reference test run as appropriate. Use exactly one primary objective. Owner and test tasks retain at least one required operation or test statement. A zero count with passing checks is inconsistent and rejected. A measured regression still scores as a failed attempt. Zero failing reliability families is valid.

- owners uses reviewer-supplied arrays of distinct nonblank site IDs. Include moved or delegated sites. Verify the boundary, count and actual maintenance improvement manually.
- tests replaces owners with the executable statements count from the same fixed files summed on each side, plus branches and mutants maps. Use true for covered outcomes and detected seeded faults. Each map reports the passing fraction over its fixed denominator. The mutation score summarizes supplied faults only.
- reliability replaces owners with families, a map of exactly four equally weighted fault families. Use true only if every required independent check for that family passes. Include normal operation in behavior. Every restored family gains 25 points, with regressions blocking eligibility.

For an actual sealed trial, verify the handoff with submission, use its forecast and abstention decision, and bind summary to that submission's trialID in the trusted checks file. Run report to verify the sealed forecast, proposal consistency and baseline. Standalone assess has no trial identity and does not award a winner bonus. The proposedIfUniqueWinner field remains hypothetical.
