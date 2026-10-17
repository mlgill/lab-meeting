# Review boundary

Establish what changed and what owns it before forming conclusions. This file is procedure only; each skill's SKILL.md defines what counts as a finding.

## Select the review mode

A branch, commit, patch or PR request is a **diff review**. Resolve its comparison below and attribute findings to that range. A request to find worthwhile improvements in a repository is **discovery**: use [discovery-report.md](discovery-report.md), pin the inspected snapshot and bounded workflows, and do not manufacture a diff from an empty comparison. Review-only discovery still authorizes no edits or PRs. If the request could mean either and would materially change coverage, resolve that ambiguity before expanding scope.

Historical replay can be a diff review of the original pinned base/head or an explicitly selected single-snapshot discovery trial. Keep the chosen mode and scope fixed; a before/fixed snapshot pair reviewed independently does not require showing either reviewer a diff. Withhold later fixes and outcome labels until initial findings are recorded. Use [the calibration protocol](../evals/calibration-protocol.md) when judging its results.

## Resolve the comparison (diff review only)

Use the first method that applies:

1. **explicit-range**: when the user supplied a range, commit, patch, or pull request number, review exactly that.
2. **working-tree**: when the user asks about uncommitted changes, compare the working tree against `HEAD`.
3. **pr-base**: when a pull request exists for the current branch, compare against its base branch. Run `gh pr view --json baseRefName,headRefName` to read both refs.
4. **merge-base**: otherwise, compare against the merge base with the target branch, `git merge-base HEAD <target>`. The target is the branch the user names; otherwise it is the remote default branch from `git symbolic-ref refs/remotes/origin/HEAD`. If that ref is unset, fall back to `origin/main` or `origin/master`, whichever exists, and say which was used.

If `git log <target>..HEAD` contains commits that are not part of this change, such as another feature's commits, the branch was likely cut from a non-default branch. Identify that branch with `git branch -r --contains <first commit of the range>` or ask the user, and record the uncertainty in the inspection note.

Never diff against `main` by assumption when the branch was cut from elsewhere. Do not silently review the whole repository.

Record the resolved method and range. Each skill reports them in its inspection note and its findings block. Resolve moving refs to full commit SHAs before inspection; record dirty changes separately. Recheck the head before reporting so findings do not silently describe a different revision.

## Supplied snapshots without Git metadata

For an explicit base/head source pair, use `explicit-range` and identify both directories plus their supplied manifest/content hashes in `comparison.range`. Compare those exact trees directly; do not fabricate SHAs or a merge base. If the coordinator withheld original commit labels for blind replay, retain the opaque case identity and content hashes; the coordinator can map those back after findings are frozen. For a single discovery snapshot, use the discovery report's artifact identity with commit null. State when hashing or provenance is unavailable and bound conclusions to the supplied files.

## Read the owners

- Read repository instructions: `CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING`, and their equivalents.
- Read the nearest code, tests, examples, and documentation that own the changed behavior.
- Inspect existing helpers, abstractions, and neighboring workflows before judging the shape of the change.
- Verify that a suspected canonical path exists and serves the same contract before claiming duplication.

## Separate new defects from old debt

In diff review, attribute each candidate to the change or to pre-existing code. Include old debt only when the change materially worsens it; a convenient cleanup is not a newly introduced regression. Discovery may report consequential existing debt, with its attribution and snapshot explicit. Keep incidental out-of-scope concerns separate from the verdict.

## Budget a large diff

When the change touches more files than you can read closely:

- With the graph available, run `detect_changes` against the resolved base to rank changed symbols by fan-in and blast radius. Read the highest-ranked first.
- Without the graph, rank by changed public interfaces and by call-site count from repository search.
- Disclose in the inspection note which files or symbols were not read.

## Match effort to the reviewer

- For `testing-integration-review`, trace the supported entry point and real package/configuration/transport boundaries, then inspect assertions and mocks.
- For `scientific-validity-review`, identify the claim, independent experimental unit and data-to-result path before judging methodology.
- For `research-code-review`, also identify the research workflow: inputs, outputs, expensive steps, partial artifacts, and what a failed run looks like.
- For `thermonuclear-code-review`, also measure material growth: changed files, before/after line counts, new branches or flags, duplicated flows, and newly widened public interfaces.
