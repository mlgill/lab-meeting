# Delivery handoff contract v1

`scripts/review-delivery.py` exports and validates existing resident receipts. It
performs no provider writes, deployment or activation and confers no authority.
Consumers keep their scope/current-provider checks. This is a reproducible view
of receipts, not another ledger.

## Declare required deliveries

After `select`, while holding repair ownership and before any external delivery
mutation (including PR creation or merge), send:

```json
{"op":"declare-deliveries","deliveries":[{"id":"source","finding":"canonical","repository":"source-alias","role":"primary","number":12,"owner":"review-and-repair","reason":"source repair"},{"id":"consumer-pin","finding":"canonical","repository":"consumer-alias","role":"companion","number":null,"owner":"review-and-repair","reason":"required consumer pin is missing"}]}
```

Declare the complete required set: primary and every known companion. Null means
missing work; a later declaration may bind a positive PR number. Once bound, the
number cannot change. Role, finding, origin and destination cannot change. The
key is `(origin host, numeric repository ID, finding ID, local delivery ID)`;
local labels may repeat across findings. Owner/reason identify the next workflow
and unfinished work; they confer no authority. Deployment targets belong to the
consumer.

A later recurrence for the same finding needs a fresh local label, for example
`source-pr34`. Finalized receipts reserve their bound labels even after settled
work leaves the pending ledger. Declaration and finish reject a historical label
bound to another PR, role or repository; declaring a null PR cannot evade this
check. Continuing the same delivery may retain its label and exact identity.

Preparation reads numeric provider ID, full name and archived state. Redirected
names and archives defer. Declarations require stable identities for both ends;
reused aliases/PR numbers cannot rebind old work. Legacy injected providers can
run existing operations without numeric identity but cannot declare handoffs.

Requirements remain in the existing ledger while the finding has unfinished
obligations. Intake/issue-only runs cannot settle them; concurrent requirements
use the composite key. Completed repair retains declarations in immutable
receipts and removes settled pending entries, so no-op runs do not revive them.
Interrupted runs never advance successful baselines.

## Export and validation

```sh
uv run ABS_PLUGIN/scripts/review-delivery.py export ABS_RUN_1/receipt.json ABS_RUN_2/receipt.json > ABS_PRIVATE/handoff.json
uv run ABS_PLUGIN/scripts/review-delivery.py validate ABS_PRIVATE/handoff.json
```

Supply relevant history chronologically, including interrupted continuations.
An explicit export with no receipt arguments produces an empty handoff with no
source or delivery claims. Consumers must still carry forward unfinished prior
obligations; an empty current export does not resolve them.
Run IDs must be unique. Sources retain exact paths and SHA-256 hashes. Validation
regenerates the output and checks hash-bound report artifacts in their original
run directories. Retain these files together; relocation requires a new export.
Outputs contain private paths and belong in private evidence, never issue bodies.

### Correct an already finalized label collision

If an earlier runner finalized a distinct recurrence under an already bound label,
preserve both original receipts. Prepare a separate private JSON correction with
exactly these fields:

```json
{"schema_version":1,"kind":"delivery-label-correction","source":{"path":"ABS_RECEIPT","sha256":"EXACT_RECEIPT_SHA256","run_id":"EXACT_RUN_ID"},"delivery":{"id":"source","finding":"canonical","repository":"source-alias","role":"primary","number":34,"owner":"review-and-repair","reason":"source repair","origin_identity":{"host":"github.com","id":123,"name":"owner/source"},"repository_identity":{"host":"github.com","id":123,"name":"owner/source"}},"new_id":"source-pr34","reason":"Distinct recurrence incorrectly reused the earlier label"}
```

`source` must match one export source exactly, including its resolved absolute
path. `delivery` must equal that receipt's original declaration in full. Only
the local label changes. The original finding, repositories, PR, head, approval
and merge evidence remain untouched. A correction requires a chronological
earlier declaration with the same label/role/repository identities and a
different bound PR. New labels must be unused within that finding's history;
duplicate amendments and cross-repository corrections reject. This does not
create missing review evidence or authorize release.

After independent review of the correction and its original evidence, use:

```sh
uv run ABS_PLUGIN/scripts/review-delivery.py export --correction ABS_CORRECTION.json ABS_RUN_1/receipt.json ABS_RUN_2/receipt.json > ABS_PRIVATE/handoff.json
uv run ABS_PLUGIN/scripts/review-delivery.py validate ABS_PRIVATE/handoff.json
```

Repeat `--correction` only for separate declarations. Corrected exports add
`corrections`, a list of exact correction paths and SHA-256 hashes. Validation
checks those hashes and regenerates the handoff from the original receipts and
amendments. Retain all originals and correction artifacts. Consumers must retain
the old delivery and its outstanding targets separately from the newly named
recurrence; this correction never transfers installed or activation success.
Exports without corrections retain their existing shape and behavior.

Export `kind = "review-delivery"`, `schema_version = 1` contains `sources`
(receipt path/hash/run), `findings` (origin identity, canonical ID, state/reason),
`deliveries` (required relationship, target identity, nullable PR, owner,
state/reason/evidence), and `unverified_legacy`.

Exports now explicitly include additive `completion_contract_version: 1`.
Each finding's `completion` is independent of delivery `state`: `unknown` for
legacy/incomplete acceptance, or the validated assessment's `source_complete` /
`blocked`, with its separate operational status and hash-bound assessment.
The [issue acceptance contract](review-cycle.md#issue-acceptance-contract-v1)
governs this evidence. Export/validate use the same validator as the resident;
they never infer acceptance from a source-verified PR. Existing receipt schemas
remain readable without fabricated completion. Regenerate older exports from
retained receipts to obtain explicitly unknown completion; unknown contract
versions reject. Consumers must keep delivery and acceptance decisions separate.

Merged proof retains reviewed/tested head, merge revision, PR URL and hash-bound
review and test-evidence reports (`base_head` only from older merge-gate receipts).
The resident reads merged state, base and head from the provider for any merge
method; export rechecks the exact-head review and artifacts. A
consumer must still judge report contents, independence and test adequacy. Cycle
completion alone is insufficient. A finding is `source-verified` only when every
declared delivery has proof. Install/deploy/activation verification stays separate.

Startup `merged-existing` PRs export delivery-only `host:repository-ID:pull:number`
identities, `role = "existing"` and `finding = null`, with the same merge proof.
They invent no canonical finding and consume no new-finding allowance. Deferred
startup PRs remain pending.

A source-linked `not-actionable` outcome retains its reason and hash-bound
reports as a no-delivery disposition. It cannot erase a previously declared
obligation. Legacy no-op records claiming no delivery need no invented evidence.

Requirements union across runs; omission cannot remove a companion. Completed
`merged-primary` continuation can retain an earlier gate only for an identical
head and merge revision. Legacy history gains no invented proof. Interrupted,
missing, draft, stale and ambiguous evidence stays pending or rejects validation.

Resident receipt schema v1 remains readable. Missing additive
`delivery_contract_version` means legacy: preserve receipts and expose missing
identity/evidence as unverified. Unknown resident, contract or export versions
reject. Completion uses the exact resident enum. No historical support matrix
is implied.

Run `uv run tests/test_review_delivery.py` from the plugin root. Real resident
fixtures cover missing companion → completed continuation → settled no-op,
targeted intake, concurrent obligations, existing PRs and alias collisions.
Sanitized fixtures cover malformed/stale/hash evidence. No live provider or
operational effects are used.
