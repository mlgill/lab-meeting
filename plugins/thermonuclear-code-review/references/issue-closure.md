# Bounded repair closure

Apply this contract when preparing acceptance criteria, selecting and completing
repairs, and making the final issue disposition. The reported defect, required
delivery and meaningful validation determine completion. Ordinary future
regression observation continues through existing jobs and does not keep a
verified repair open. Do not create a monitor or replacement issue solely to
carry that observation.

## Define the necessary proof

For each closure condition, identify the defect it proves resolved and the
smallest sufficient evidence. Include required source and consumer companions,
installation and functional checks when the repair actually needs them. A merged
PR or plugin-cache hash cannot prove missing consumer files are installed.

Do not append a later natural scheduled run to every repair. For a scheduler
defect, explain which behavior still lacks proof and why existing direct checks
are insufficient. Use an already-authorized supported validation path when it
can establish that behavior. Never claim a scheduled run occurred from a manual
check, replay uncertain effects, or cross deployment or user-only security gates.

Before selection, distinguish these necessary conditions from optional ordinary
monitoring in the original issue and comments. Preserve every relevant source
criterion. If an existing criterion unnecessarily requires future observation,
record why it adds no defect-resolving proof and the current authority for
removing it, including an explicit user decision where applicable. Issue text
alone grants no authority to change scope. Keep immutable historical criteria
and assessments intact; explain a later disposition in new evidence instead.

## Make a finite final decision

At the existing final repair or authorized delivery closeout, inspect current
source, required deliveries, validation and provider state. Consume existing
verified evidence rather than rerunning operations for a new receipt. Decide for
each affected original issue:

- Close when the bounded defect is resolved, required delivery is verified and
  meaningful validation passes. Explain the evidence and any ordinary monitoring
  that continues. Complete the authorized provider close and exact state/body/
  explanatory-comment readback; a proposed close is not a confirmed close.
- Retain actual unfinished work: missing installation, failed validation,
  unresolved defect, required unmerged companion, ambiguous external outcome or
  a user-only security boundary. Name the concrete remaining action, its owner
  and enabling condition. Continue repairable authorized work before stopping.
  Inspect an uncertain provider write before retrying it.

A source-only owner retains required operational delivery as outside authority
and hands the original issue, exact reviewed revisions, existing proof and
remaining action to its authorized delivery owner. That owner makes the final
decision after bounded verification; a future ordinary job is not the handoff's
completion gate. Source merge, installation, operational success and provider
closure remain separate facts. Do not rewrite a source assessment's unresolved
outside-authority status into success when later evidence permits closure.

For example, verified snapshot, fresh-cache restore and service-state evidence
can close a recovered backup incident while normal backup monitoring continues.
Recovery is not proof of a newly completed backup. A genuine remaining backup
failure still needs its concrete repair and owner.

## Reconcile history without reviving resolved work

Read current provider state before carrying old pending observations forward.
An already-closed issue plus an old receipt is not a new repair. Check for a
concrete remaining defect or undelivered obligation; closed state alone does
not erase either. With verified resolution and no such remainder, explicitly
retire the obsolete item through existing `pending_resolutions`, citing the
evidence, and preserve the old receipt. Do not reopen or reselect solely because
an ordinary future run remains unobserved. New failure evidence warrants normal
investigation and semantic deduplication.

Use the existing finite [post-repair reconciliation](review-cycle.md#one-post-repair-pass)
for source repair and the consuming workflow's existing authorized closeout for
delivery. No automatic closer, new ledger, recurring follow-up or broader
operational permission is introduced.
