# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Issue acceptance evidence, separate from delivery. No provider mutations."""

import hashlib
import json


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError("completion: " + message)


def text(value):
    return type(value) is str and bool(value.strip())


CRITERION_STATUSES = ("satisfied", "unresolved")
BLOCKER_KINDS = ("authority", "security", "ownership", "external", "unrecoverable", "disproportionate")
# Beside the nulls of template(): the values validate() accepts.
FILL = {
    "authority": "the invoking authority and source scope",
    "report": "file inside the run directory",
    "criteria[].status": list(CRITERION_STATUSES),
    "criteria[].evidence": "one or more files inside the run directory",
    "criteria[] with status unresolved": {
        "blocker_kind": list(BLOCKER_KINDS),
        "blocker": "text",
        "why_stop": "text",
        "next_condition": "text",
        "alternatives": [{"approach": "text", "result": "text"}],
    },
    "review": {
        "reviewer": "text",
        "independent": True,
        "approved": True,
        "report": "add only when no recorded PR of this finding carries final_review",
    },
}


def template(issue, independent_required):
    """One assessment with an entry per selected criterion; every judgment is null."""
    value = {
        "finding": issue["id"],
        "authority": None,
        "report": None,
        "criteria": [{"id": item["id"], "status": None, "evidence": []} for item in criteria(issue)],
    }
    if independent_required:
        value["review"] = {"reviewer": None, "independent": None, "approved": None}
    return value


def criteria(issue):
    items = issue.get("acceptance_criteria")
    require(type(items) is list and items, "selection requires acceptance_criteria")
    require(
        all(
            type(item) is dict
            and set(item) == {"id", "description", "scope"}
            and text(item["id"])
            and text(item["description"])
            and item["scope"] in {"source", "outside-authority"}
            for item in items
        ),
        "criteria need id, description and source/outside-authority scope",
    )
    require(
        len({item["id"] for item in items}) == len(items) and any(item["scope"] == "source" for item in items),
        "criteria require unique IDs and source work",
    )
    return items


def select_criteria(issue):
    """Fill what a selection may omit: the summary as the one source criterion, and positional ids."""
    if "acceptance_criteria" not in issue:
        issue["acceptance_criteria"] = [{"description": issue["summary"], "scope": "source"}]
    items = issue["acceptance_criteria"]
    require(
        type(items) is list and all(type(item) is dict for item in items),
        "acceptance_criteria must be a list of objects",
    )
    for number, item in enumerate(items, 1):
        if "id" not in item:
            item["id"] = str(number)
    return criteria(issue)


def statuses(expected, entries):
    scopes = {item["id"]: item["scope"] for item in expected}
    blocked = any(entry.get("status") != "satisfied" and scopes.get(entry.get("id")) == "source" for entry in entries)
    return (
        "blocked" if blocked else "source_complete",
        "outside-authority" if "outside-authority" in scopes.values() else "not-applicable",
    )


def pr_artifacts(pr):
    """Hash-bound files of a recorded PR; merge_gate is how older receipts hold the test evidence."""
    return ([pr["test_evidence"]] if "test_evidence" in pr else []) + [
        pr[field]["report"] for field in ("final_review", "merge_gate") if field in pr
    ]


def context(issue, record):
    return {
        "selection": fingerprint(issue),
        "source_head": record["reviewed_head"],
        "reports": record["reports"],
        "prs": [
            {"number": pr["number"], "head": pr["head"]}
            for pr in record["prs"]
            if issue["id"] in pr.get("issue_ids", [])
        ],
    }


def validate(issue, record, assessment, read_artifact, independent_required):
    """Validate the stored contract; callers also recheck current provider heads.

    read_artifact accepts and verifies a hash-bound reference. Schema and linkage
    are enforceable; the reviewer remains responsible for the truth of evidence.
    """
    expected = criteria(issue)
    require(
        type(assessment) is dict and type(assessment.get("version")) is int and assessment["version"] == 1,
        "unsupported assessment version",
    )
    require(
        assessment.get("finding") == issue["id"] and assessment.get("context") == context(issue, record),
        "finding, selection, source head, PR heads or reports mismatch",
    )
    require(text(assessment.get("authority")), "explain the invoking authority and source scope")
    read_artifact(assessment["report"])
    entries = assessment["criteria"]
    require(
        type(entries) is list
        and len(entries) == len(expected)
        and {item["id"] for item in entries} == {item["id"] for item in expected},
        "assess every selected criterion exactly once",
    )
    scopes = {item["id"]: item["scope"] for item in expected}
    source_status, operational_status = statuses(expected, entries)
    for entry in entries:
        require(entry["status"] in CRITERION_STATUSES, "invalid criterion status")
        require(type(entry["evidence"]) is list and entry["evidence"], "criterion needs concrete evidence artifacts")
        for atom in entry["evidence"]:
            read_artifact(atom)
        if entry["status"] == "unresolved":
            require(
                entry.get("blocker_kind") in BLOCKER_KINDS, "blocker_kind must identify an evidenced stopping boundary"
            )
            require(
                all(text(entry.get(key)) for key in ("blocker", "why_stop", "next_condition")),
                "unresolved criterion needs blocker, why_stop and next_condition",
            )
            alternatives = entry.get("alternatives")
            require(
                type(alternatives) is list
                and alternatives
                and all(
                    type(item) is dict
                    and set(item) == {"approach", "result"}
                    and all(text(value) for value in item.values())
                    for item in alternatives
                ),
                "unresolved criterion needs bounded alternatives and results "
                "(including established authority boundaries)",
            )
        else:
            require(
                scopes[entry["id"]] == "source",
                "outside-authority acceptance must remain unresolved in this source run",
            )
            require(
                not any(
                    key in entry for key in ("blocker_kind", "blocker", "why_stop", "next_condition", "alternatives")
                ),
                "satisfied criterion contradicts blocker fields",
            )
    require(assessment["source_status"] == source_status, "source status contradicts criteria")
    require(
        source_status != "blocked"
        or not any(item["id"] == issue["id"] and item["status"] == "not-actionable" for item in record["issues"]),
        "not-actionable outcome contradicts unresolved source criteria",
    )
    require(
        assessment["operational_status"] == operational_status,
        "operational acceptance is separate from source completion",
    )
    review = assessment.get("review")
    if independent_required:
        require(
            type(review) is dict
            and text(review.get("reviewer"))
            and review.get("independent") is True
            and review.get("approved") is True,
            "independent reviewer must approve full criteria and blockers",
        )
        read_artifact(review["report"])
        for pr in record["prs"]:
            if issue["id"] in pr.get("issue_ids", []) and "final_review" in pr:
                require(
                    review["report"] == pr["final_review"]["report"],
                    "use the same independent patch review for issue acceptance",
                )
    return assessment


def recheck(cycle, issues, record, stored):
    require(
        type(stored) is list
        and len(stored) == len(issues)
        and {item["finding"] for item in stored} == {item["id"] for item in issues},
        "every selected finding needs one assessment",
    )

    def freeze(atom):
        require(
            type(atom) is dict and set(atom) == {"path", "sha256"} and cycle.artifact(atom["path"]) == atom,
            "review report changed after recording; evidence changed or artifact hash mismatch",
        )

    for issue in issues:
        item = next(item for item in stored if item["finding"] == issue["id"])
        validate(issue, record, item, freeze, cycle.values.get("final_review") is True)
    return stored


def prepare(cycle, issues, record, supplied):
    """Build the stored assessments from the agent's judgments and file paths.

    The launcher adds the hashes, the context and both statuses; the review
    report is the recorded PR's final review when there is one.
    """
    require(
        type(supplied) is list
        and all(
            type(item) is dict and set(item) <= {"finding", "authority", "report", "criteria", "review"}
            for item in supplied
        ),
        "an assessment takes finding, authority, report, criteria and review; the launcher computes the rest",
    )
    built = []
    for item in supplied:
        issue = next((issue for issue in issues if issue["id"] == item.get("finding")), None)
        entries = item.get("criteria")
        require(
            issue is not None
            and type(entries) is list
            and all(type(entry) is dict and type(entry.get("evidence")) is list for entry in entries),
            "assessment needs a selected finding and criteria with id, status and evidence file paths",
        )
        entries = [{**entry, "evidence": [cycle.artifact(path) for path in entry["evidence"]]} for entry in entries]
        source_status, operational_status = statuses(criteria(issue), entries)
        value = {
            "version": 1,
            "finding": issue["id"],
            "authority": item.get("authority"),
            "context": context(issue, record),
            "report": cycle.artifact(item.get("report")),
            "source_status": source_status,
            "operational_status": operational_status,
            "criteria": entries,
        }
        if type(item.get("review")) is dict:
            final = [
                pr["final_review"]["report"]
                for pr in record["prs"]
                if issue["id"] in pr.get("issue_ids", []) and "final_review" in pr
            ]
            require(
                final or "report" in item["review"],
                "review needs a report path when no recorded PR carries the final review",
            )
            value["review"] = {
                **item["review"],
                "report": cycle.artifact(item["review"]["report"]) if "report" in item["review"] else final[0],
            }
        built.append(value)
    return recheck(cycle, issues, record, built)


def verify(cycle, provider=True):
    for rid, record in cycle.receipt["records"].items():
        issues = [issue for issue in cycle.receipt["selected_issues"] if issue["repository"] == rid]
        if issues:
            require(
                type(cycle.receipt.get("completion_contract_version")) is int
                and cycle.receipt["completion_contract_version"] == 1,
                "legacy completion is unknown; cannot certify repair",
            )
            recheck(cycle, issues, record, record.get("completion_assessments"))
        for atom in record["reports"].values():
            require(cycle.artifact(atom["path"]) == atom, "discovery report changed after recording")
        if not provider:
            continue  # finish already validates deliveries from one fresh snapshot.
        repo = cycle.repository(rid)
        live = None
        for pr in record["prs"]:
            require(
                "delivery_state" in pr and "draft" in pr, "legacy PR readiness is unverified; refresh and record again"
            )
            if pr["delivery_state"] in {"merged", "merged-primary", "merged-existing"}:
                actual = (
                    cycle.verify_merged_primary(repo, pr)[0]
                    if pr["delivery_state"] == "merged-primary"
                    else cycle.verify_merged_delivery(repo, pr)
                )
                require(actual["merge_commit"] == pr["merge_commit"], "merged PR changed after recording")
            else:
                if live is None:
                    live = cycle.provider.open_prs(repo["configuration"]["values"]["remote"])
                for item in live:
                    if item["number"] == pr["number"]:
                        cycle.verify_delivery_identity(repo, item)
                require(
                    any(
                        item["number"] == pr["number"]
                        and item["head"] == pr["head"]
                        and item["draft"] == pr["draft"]
                        and item["base_ref"] == repo["base_ref"]
                        for item in live
                    ),
                    "PR head/base/readiness changed",
                )
            for atom in pr_artifacts(pr):
                require(cycle.artifact(atom["path"]) == atom, "independent review or merge evidence changed")
