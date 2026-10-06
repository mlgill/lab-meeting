# Structural review rubric

Use this rubric to test a suspected problem. It is a set of questions, not a requirement to manufacture a finding in every category.

## 1. Simplify the model

- Can a different ownership boundary remove whole conditionals, adapters, or modes?
- Is the change modeling one concept in two places?
- Does a new flag create a cross-product of states that should be separate commands, types, or policies?
- Does the proposed remedy delete complexity, or merely move it?

Prefer the design that feels inevitable once the domain rule is stated plainly.

## 2. Keep one canonical path

- Is adjacent code already responsible for this behavior?
- Did the change extend the canonical path or create a second implementation?
- Are conversion, validation, defaults, and error handling repeated at multiple boundaries?
- Would moving the rule to its owning layer simplify every caller?

Inspect actual implementations and call sites before claiming duplication. Similar names can encode different contracts.

## 3. Control branching and state

- Are feature checks scattered through an otherwise general workflow?
- Do nested branches combine independent concerns such as selection, validation, transformation, and output?
- Can an explicit data model or dispatcher make invalid states unrepresentable?
- Does fallback behavior conceal a missing invariant or turn errors into silent behavior changes?

A centralized tangle is not automatically better than scattered tangles. Seek a simpler state model.

## 4. Make abstractions earn their keep

Flag an abstraction when it adds names, layers, or configuration without reducing repetition or clarifying ownership. Common examples include:

- pass-through helpers used once;
- generic containers around one concrete shape;
- wrappers that only rename an existing API;
- callback machinery where a direct sequence is clearer;
- refactors that distribute the same concept count across more files.

Do not reject a small helper merely because it is small. Pure boundary helpers can make alignment, validation, or testing substantially safer.

## 5. Clean boundaries and types

- Are required values represented as optional and patched over later?
- Do broad maps, untyped objects, casts, or sentinel values hide the real contract?
- Does an API expose storage or framework details that belong behind the boundary?
- Are validation and normalization performed once at entry, or repeatedly downstream?

Recommend stronger types or models only when they simplify control flow or prevent a demonstrated class of mistakes.

## 6. Check growth and decomposition

Compare the changed file's size before and after the change and against nearby modules. Scrutinize:

- a file newly crossing roughly 1,000 lines;
- a single function coordinating several distinct stages;
- a feature that adds large branches to an established multipurpose entry point;
- duplicated tests or fixtures caused by unclear module ownership.

Suggest a split by responsibility, not by arbitrary line count. State what each resulting module would own and which branches disappear.

## 7. Orchestration and failure behavior

- Can independent work run together without making the implementation harder to understand?
- Can related writes leave externally visible partial state?
- Is validation completed before destructive or irreversible work begins?
- Are retries, fallbacks, and cleanup bounded and explicit?

Prioritize atomicity and legibility over speculative performance gains.

## 8. Tests and documentation

Tests should protect the simplified contract, not mirror private implementation details. Look for:

- missing regression coverage at ownership boundaries;
- snapshots or mocks that allow impossible states;
- tests duplicated across parallel paths;
- public behavior that exists only in a plan or review description;
- comments explaining tangled code that a better model could remove.

## Finding strength

Treat an issue as a blocker only when the current structure creates a concrete regression, substantial ongoing complexity, unsafe partial state, or a clearly avoidable architecture split. Use a strong improvement when the cost is real but the best boundary requires judgment. Label a suggestion as a judgment call when multiple designs are comparably sound.

Before reporting, try to disprove the finding:

- Is the complexity required by an external contract?
- Is the large file generated, declarative, or unusually cohesive?
- Does the proposed abstraction add more concepts than it removes?
- Would the rewrite expand scope or risk behavior without enough benefit?
- Is the apparent duplication temporary migration code with a documented removal path?

Drop findings that do not survive this check.
