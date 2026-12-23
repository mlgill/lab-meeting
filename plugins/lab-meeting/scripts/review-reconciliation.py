# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""One finite, agent-judged post-repair pass; no provider mutations here."""

import json


def required(receipt):
    """Whether this run must end repair with one reconciliation pass before finish."""
    merged_existing = any(
        pr.get("delivery_state") in {"merged-existing", "deferred-existing"}
        for record in receipt["records"].values()
        for pr in record["prs"]
    )
    return receipt["repair"]["permission"] == "authorized" and bool(receipt["selected_issues"] or merged_existing)


def snapshot(cycle):
    state = cycle.receipt.get("reconciliation")
    if state is None:
        cycle_require(cycle, cycle.receipt["repair"]["owner"], "reconciliation requires the repair owner")
        cycle_require(cycle, cycle.receipt["selection_frozen"], "freeze selection before ending repair")
        selected = {rid for rid, repo in cycle.receipt["repositories"].items() if repo["selected"]}
        cycle_require(cycle, set(cycle.receipt["records"]) == selected, "record every repository before ending repair")
        cycle.completion_verify()
        # Delivery is over even if provider refresh fails. Never reacquire or begin
        # a second repair batch. The explicit failed snapshot can be deferred honestly.
        cycle.release_repair()
        state = {"status": "frozen", "repositories": {}, "records": {}}
        cycle.receipt["reconciliation"] = state
        cycle.save()
    else:
        # Only a freeze interrupted before its context artifact may be completed;
        # ownership is already released and no second batch can start.
        cycle_require(cycle, "artifact" not in state, "reconciliation snapshot is already frozen")
        state["repositories"] = {}
    for rid, repo in cycle.receipt["repositories"].items():
        if rid not in cycle.receipt["repair"]["repositories"]:
            continue
        try:
            current = cycle.provider.prepare(
                repo["configuration"], cycle.run_id + "-reconcile", cycle.run_dir / "unused"
            )
            before = {issue["number"]: issue for issue in cycle.receipt["repair"]["start_issues"][rid]}
            changed = [issue for issue in current["open_issues"] if before.get(issue["number"]) != issue]
            state["repositories"][rid] = {
                "context": current,
                "issues": current["open_issues"],
                "changed_issues": changed,
            }
        except (ValueError, OSError, KeyError) as error:
            state["repositories"][rid] = {"error": str(error)}
    path = cycle.run_dir / "reconciliation-context.json"
    path.write_text(json.dumps(state["repositories"], indent=2, sort_keys=True) + "\n")
    path.chmod(0o600)
    state["artifact"] = cycle.artifact(str(path))
    cycle.save()
    return {
        "status": "frozen",
        "context_path": str(path),
        "repositories": {
            rid: {
                "issue_numbers": [item["number"] for item in value["issues"]],
                "changed_issue_numbers": [item["number"] for item in value["changed_issues"]],
            }
            if "context" in value
            else {"error": value["error"]}
            for rid, value in state["repositories"].items()
        },
    }


def cycle_require(cycle, condition, message):
    cycle.require(condition, message)


DISPOSITIONS = ("remaining", "redundant", "deferred")
DEFERRED_WRITES = ("not-attempted", "unknown", "failed")
# Beside the nulls of template(): the values record() accepts.
FILL = {
    "status": ["reviewed", "deferred"],
    "report": "file inside the run directory",
    "decisions[].status": list(DISPOSITIONS),
    "decisions[] with status remaining": {
        "write_status": "confirmed",
        "body_file": "file",
        "comment_file": "file",
        "remaining_work": "text",
    },
    "decisions[] with status redundant": {
        "write_status": "confirmed",
        "body_file": "file",
        "comment_file": "file",
        "canonical": [
            {"kind": "issue", "number": "open canonical issue"},
            {"kind": "implementation", "head": "current default SHA", "url": "its commit URL"},
        ],
    },
    "decisions[] with status deferred": {"write_status": list(DEFERRED_WRITES)},
}


def template(cycle, request):
    """The reconcile request of one frozen repository: one decision per frozen issue, every judgment null."""
    cycle_require(cycle, set(request) == {"op", "repository"}, "reconcile-template requires repository only")
    state = cycle.receipt.get("reconciliation")
    cycle_require(cycle, state is not None and "artifact" in state, "freeze reconciliation snapshot first")
    rid = request["repository"]
    cycle_require(cycle, rid in state["repositories"], "unknown reconciliation repository")
    frozen = state["repositories"][rid]
    if "error" in frozen:
        value = {
            "op": "reconcile",
            "repository": rid,
            "status": "deferred",
            "reason": None,
            "report": None,
            "decisions": [],
        }
    else:
        value = {
            "op": "reconcile",
            "repository": rid,
            "status": None,
            "report": None,
            "decisions": [
                {"number": issue["number"], "status": None, "reason": None, "write_status": None}
                for issue in frozen["issues"]
            ],
        }
    return cycle.template("reconcile", rid, value, FILL)


def record(cycle, request):
    state = cycle.receipt.get("reconciliation")
    cycle_require(cycle, state is not None, "freeze reconciliation snapshot first")
    rid = request["repository"]
    cycle_require(cycle, rid in state["repositories"], "unknown reconciliation repository")
    frozen = state["repositories"][rid]
    decisions = request["decisions"]
    cycle_require(cycle, type(decisions) is list, "decisions must be a list")
    report = cycle.artifact(request["report"])
    if "error" in frozen:
        cycle_require(
            cycle,
            not decisions
            and request["status"] == "deferred"
            and type(request.get("reason")) is str
            and bool(request["reason"].strip()),
            "failed snapshot requires explicit deferred report",
        )
        result = {"status": "deferred", "reason": request["reason"], "report": report, "decisions": []}
    else:
        cycle_require(cycle, request["status"] in {"reviewed", "deferred"}, "invalid reconciliation status")
        source = {issue["number"]: issue for issue in frozen["issues"]}
        cycle_require(
            cycle,
            len(decisions) == len(source) and {item["number"] for item in decisions} == set(source),
            "account for every frozen issue exactly once",
        )
        repo = cycle.repository(rid)
        all_deferred = all(item["status"] == "deferred" for item in decisions)
        current = (
            frozen["context"]
            if all_deferred
            else cycle.provider.prepare(
                repo["configuration"], cycle.run_id + "-reconcile-check", cycle.run_dir / "unused"
            )
        )
        context_matches = (
            current["head"] == frozen["context"]["head"] and current["open_prs"] == frozen["context"]["open_prs"]
        )
        verified = []
        for decision in decisions:
            cycle_require(
                cycle,
                type(decision.get("reason")) is str and bool(decision["reason"].strip()),
                "disposition needs concrete evidence/reason",
            )
            status = decision["status"]
            cycle_require(cycle, status in DISPOSITIONS, "invalid reconciliation disposition")
            if status == "deferred":
                cycle_require(cycle, decision["write_status"] in DEFERRED_WRITES, "deferred writes must be honest")
                verified.append(dict(decision))
                continue
            cycle_require(
                cycle,
                context_matches,
                "repository/PR context changed; defer affected decisions without a second snapshot",
            )
            # The agent names the files it published as the issue body and the
            # explanation. Provider readback proves effects rather than trusting a
            # command exit status; whitespace at either end of a file is not content.
            actual = cycle.provider.issue(repo["configuration"]["values"]["remote"], decision["number"])
            identity = repo["repository_identity"]
            for issue in (source[decision["number"]], actual):
                cycle.issue_eligible(issue, identity["host"], identity["name"])
            cycle_require(
                cycle, decision["write_status"] == "confirmed", "successful disposition requires confirmed write"
            )
            files = {key: cycle.artifact(decision[key]) for key in ("body_file", "comment_file")}
            body, posted = ((cycle.run_dir / atom["path"]).read_text().strip() for atom in files.values())
            cycle_require(cycle, bool(posted), "reconciliation requires explanatory comment")
            cycle_require(
                cycle,
                (actual["body"] or "").strip() == body
                and any(comment["body"].strip() == posted for comment in actual["comments"]),
                "issue body/comment readback mismatch",
            )
            decision = {**decision, **files}
            if status == "remaining":
                cycle_require(
                    cycle,
                    actual["state"] == "open" and bool(decision["remaining_work"].strip()),
                    "partial/remaining work must stay open with a concrete repair plan",
                )
            else:
                cycle_require(cycle, actual["state"] == "closed", "redundant issue closure not confirmed")
                canonical = decision["canonical"]
                if canonical["kind"] == "issue":
                    cycle_require(
                        cycle, canonical["number"] != decision["number"], "duplicate requires another canonical issue"
                    )
                    target = cycle.provider.issue(repo["configuration"]["values"]["remote"], canonical["number"])
                    cycle_require(
                        cycle,
                        target["state"] == "open" and target["url"] in posted,
                        "duplicate requires linked open canonical issue",
                    )
                else:
                    cycle_require(
                        cycle,
                        canonical["kind"] == "implementation"
                        and canonical["head"] == current["head"]
                        and canonical["url"]
                        == cycle.provider.commit_url(repo["configuration"]["values"]["remote"], current["head"])
                        and canonical["url"] in posted,
                        "canonical proposed PR is insufficient; require current implementation or canonical issue",
                    )
            verified.append({**decision, "readback": actual})
        result = {
            "status": request["status"],
            "report": report,
            "decisions": verified,
            "head": current["head"],
            "open_prs": current["open_prs"],
        }
    state["records"][rid] = result
    cycle.save()
    return {"status": "reconciled", "repository": rid}


def verify_finish(cycle):
    if not required(cycle.receipt):
        return
    state = cycle.receipt.get("reconciliation")
    cycle_require(
        cycle,
        state is not None and "artifact" in state and not cycle.receipt["repair"]["owner"],
        "end repair and complete one reconciliation pass before finish",
    )
    cycle_require(
        cycle,
        set(state["records"]) == set(state["repositories"]),
        "every reconciliation repository needs an explicit report",
    )
    cycle_require(
        cycle, cycle.artifact(state["artifact"]["path"]) == state["artifact"], "frozen reconciliation context changed"
    )
    for record in state["records"].values():
        cycle_require(
            cycle, cycle.artifact(record["report"]["path"]) == record["report"], "reconciliation report changed"
        )
