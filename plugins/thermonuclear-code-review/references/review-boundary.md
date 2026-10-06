# Review boundary

Establish what changed and what owns it before forming conclusions. This file is procedure only; each skill's SKILL.md defines what counts as a finding.

## Resolve the comparison

Use the first method that applies:

1. **explicit-range**: when the user supplied a range, commit, patch, or pull request number, review exactly that.
2. **working-tree**: when the user asks about uncommitted changes, compare the working tree against `HEAD`.
3. **pr-base**: when a pull request exists for the current branch, compare against its base branch. Run `gh pr view --json baseRefName,headRefName` to read both refs.
4. **merge-base**: otherwise, compare against the merge base with the target branch, `git merge-base HEAD <target>`. The target is the branch the user names; otherwise it is the remote default branch from `git symbolic-ref refs/remotes/origin/HEAD`. If that ref is unset, fall back to `origin/main` or `origin/master`, whichever exists, and say which was used.

If `git log <target>..HEAD` contains commits that are not part of this change, such as another feature's commits, the branch was likely cut from a non-default branch. Identify that branch with `git branch -r --contains <first commit of the range>` or ask the user, and record the uncertainty in the inspection note.

Never diff against `main` by assumption when the branch was cut from elsewhere. Do not silently review the whole repository.

Record the resolved method and range. Each skill reports them in its inspection note and its findings block.

## Read the owners

- Read repository instructions: `CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING`, and their equivalents.
- Read the nearest code, tests, examples, and documentation that own the changed behavior.
- Inspect existing helpers, abstractions, and neighboring workflows before judging the shape of the change.
- Verify that a suspected canonical path exists and serves the same contract before claiming duplication.

## Separate new defects from old debt

Attribute each candidate finding to the change or to pre-existing code. Flag old debt only when the change materially worsens it or a small in-scope restructuring removes it.

## Budget a large diff

When the change touches more files than you can read closely:

- With the graph available, run `detect_changes` against the resolved base to rank changed symbols by fan-in and blast radius. Read the highest-ranked first.
- Without the graph, rank by changed public interfaces and by call-site count from repository search.
- Disclose in the inspection note which files or symbols were not read.

## Match effort to the reviewer

- For `research-code-review`, also identify the research workflow: inputs, outputs, expensive steps, partial artifacts, and what a failed run looks like.
- For `thermonuclear-code-review`, also measure material growth: changed files, before/after line counts, new branches or flags, duplicated flows, and newly widened public interfaces.
