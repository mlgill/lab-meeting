# Simulated reference disclosure

The optional CLI supports a trusted controller experiment. It performs no native skill discovery or reference file reads on behalf of the model. Do not infer native loader enforcement.

Freeze one JSON spec per pair with fields input (a synthetic freeze input) and references (a dictionary of lower-case slug names to nonempty strings). Keep all required behavior, safety and selection criteria in input.contract. No relevance keys or answers belong in a spec. Pin the exact spec bytes with SHA-256 before inference. Keep a private expected request set separately.

Run `layout SPEC CLIENT PINS NEW_DIR SHA256 flat` and the same command with menu and a separate directory. Flat appends all blocks directly. Menu spends one additional model call selecting names. A strict allowlist rejects unknown names and records duplicates. Blocks are delivered once in original order. Each successful preparation writes task.json. Run the ordinary `run NEW_DIR/task.json CLIENT PINS NEW_TRIAL` with the same client after checking layout.json for the expected digest and client. Keep the reserved directory on failure. No automatic retry.

The follow-up is a fresh same-case replay with selected text repeated in both task phases. It is not a persistent chat. Compare outcomes with the full overhead of selection, forecast and implementation. Count duplicate requests separately. Report precision only for nonempty requests and recall only for nonempty expected sets. A flat delivery does not count as a model request. Use synthetic public material only. See [requirements and subscription limits](README.md).
