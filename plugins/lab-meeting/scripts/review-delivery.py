# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Export/validate delivery evidence from review-cycle receipts. No provider writes."""

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

COMPLETED = {"completed", "completed-with-deferrals"}
_spec = importlib.util.spec_from_file_location("review_completion", Path(__file__).with_name("review-completion.py"))
completion = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(completion)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(value):
    require(
        type(value) is dict
        and set(value) == {"host", "id", "name"}
        and type(value["id"]) is int
        and value["id"] > 0
        and type(value["host"]) is str
        and re.fullmatch(r"[a-z0-9.-]+", value["host"])
        and type(value["name"]) is str
        and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value["name"]),
        "invalid stable repository identity",
    )
    return f"{value['host']}:{value['id']}"


def revision(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{40,64}", value) is not None


def artifact(root, atom):
    require(type(atom) is dict and set(atom) == {"path", "sha256"}, "invalid evidence reference")
    path = (root / atom["path"]).resolve(strict=True)
    require(path.is_relative_to(root) and path.is_file() and sha(path) == atom["sha256"], "evidence hash/path mismatch")
    return atom


def export(paths, correction_paths=()):
    """Union required deliveries across chronological receipts; latest evidence wins.

    An interrupted update supersedes old success conservatively. Omission never
    removes a requirement. Repeating identical inputs is idempotent.
    """
    sources, receipts, runs = [], [], set()
    for raw in paths:
        path = Path(raw).resolve(strict=True)
        value = json.loads(path.read_text())
        require(value["schema_version"] == 1, "unsupported resident receipt version")
        require(value["status"] in COMPLETED | {"incomplete"}, "unsupported resident completion state")
        version = value["delivery_contract_version"] if "delivery_contract_version" in value else None
        require(version in (None, 1), "unsupported delivery contract version")
        require(value["run_id"] not in runs, "duplicate run receipt")
        runs.add(value["run_id"])
        sources.append({"path": str(path), "sha256": sha(path), "run_id": value["run_id"]})
        receipts.append((value, path.parent, version))
    require(
        [r["started_at"] for r, _, _ in receipts] == sorted(r["started_at"] for r, _, _ in receipts),
        "receipts must be chronological",
    )
    # Corrections are explicit, hash-bound naming amendments, never replacement
    # receipts or permission to alter a PR identity or its approval evidence.
    corrections, renames = [], {}
    declared_keys = {
        (identity(item["origin_identity"]), item["finding"], item["id"])
        for receipt, _, version in receipts
        if version == 1
        for item in receipt["delivery_requirements"]
    }
    for raw in correction_paths:
        path = Path(raw).resolve(strict=True)
        correction = json.loads(path.read_text())
        require(
            type(correction) is dict
            and set(correction) == {"schema_version", "kind", "source", "delivery", "new_id", "reason"}
            and type(correction["schema_version"]) is int
            and correction["schema_version"] == 1
            and correction["kind"] == "delivery-label-correction",
            "invalid delivery label correction",
        )
        require(
            type(correction["reason"]) is str
            and correction["reason"].strip()
            and type(correction["new_id"]) is str
            and correction["new_id"].strip(),
            "correction requires new label and reason",
        )
        matches = [index for index, source in enumerate(sources) if source == correction["source"]]
        require(len(matches) == 1, "correction source receipt/hash mismatch")
        index = matches[0]
        receipt, _, version = receipts[index]
        item = correction["delivery"]
        require(
            version == 1 and item in receipt["delivery_requirements"],
            "correction declaration differs from source receipt",
        )
        key = (identity(item["origin_identity"]), item["finding"], item["id"])
        earlier = [
            prior
            for old, _, contract in receipts[:index]
            if contract == 1
            for prior in old["delivery_requirements"]
            if (identity(prior["origin_identity"]), prior["finding"], prior["id"]) == key
        ]
        require(
            earlier
            and all(
                all(prior[field] == item[field] for field in ("role", "origin_identity", "repository_identity"))
                for prior in earlier
            )
            and type(item["number"]) is int
            and any(type(prior["number"]) is int and prior["number"] != item["number"] for prior in earlier),
            "correction requires an earlier same-repository delivery label collision",
        )
        new_key = (key[0], key[1], correction["new_id"])
        require(new_key not in declared_keys, "correction label already declared")
        rename_key = (receipt["run_id"], key)
        require(rename_key not in renames, "duplicate correction for source declaration")
        declared_keys.add(new_key)
        renames[rename_key] = correction["new_id"]
        corrections.append({"path": str(path), "sha256": sha(path)})
    requirements, observations, findings, legacy, existing, dispositions = {}, {}, {}, [], {}, {}
    external = {}
    for receipt, root, version in receipts:
        repositories = receipt["repositories"]
        for repo in repositories.values():
            if "repository_identity" in repo:
                identity(repo["repository_identity"])
        selected = {item["id"]: item for item in receipt["selected_issues"]}
        completion_version = receipt.get("completion_contract_version")
        require(
            completion_version is None or type(completion_version) is int and completion_version == 1,
            "unsupported completion contract version",
        )
        no_delivery = {}
        for rid, record in receipt["records"].items():
            for outcome in record["issues"] if "issues" in record else []:
                if outcome["status"] == "not-actionable" and receipt["status"] in COMPLETED:
                    require(
                        type(outcome["reason"]) is str
                        and outcome["reason"].strip()
                        and revision(record["reviewed_head"])
                        and record["reviewed_head"] == repositories[rid]["head"]
                        and type(record["reports"]) is dict
                        and record["reports"],
                        "not-actionable disposition requires source-linked reports/reason",
                    )
                    no_delivery[outcome["id"]] = {
                        "run_id": receipt["run_id"],
                        "head": record["reviewed_head"],
                        "reason": outcome["reason"],
                        "reports": {name: artifact(root, atom) for name, atom in record["reports"].items()},
                    }
        if version is None and (
            any(item["id"] not in no_delivery for item in selected.values())
            or any(record["prs"] for record in receipt["records"].values())
            or bool(receipt.get("delivery_requirements"))
        ):
            legacy.append({"run_id": receipt["run_id"], "reason": "legacy delivery contract/evidence is unverified"})
        for item in selected.values():
            repo = repositories[item["repository"]]
            if "repository_identity" not in repo:
                if item["id"] not in no_delivery:
                    legacy.append(
                        {
                            "run_id": receipt["run_id"],
                            "finding": item["id"],
                            "reason": "legacy repository identity is unverified",
                        }
                    )
                continue
            origin = repo["repository_identity"]
            key = identity(origin) + ":" + item["id"]
            findings[key] = {
                "id": key,
                "finding": item["id"],
                "repository_identity": origin,
                "summary": item["summary"],
            }
            assessment_record = receipt["records"].get(item["repository"])
            status = {"state": "unknown", "reason": "legacy or incomplete issue acceptance is unverified"}
            if completion_version == 1 and assessment_record is not None:
                require(
                    assessment_record["reviewed_head"] == repo["head"],
                    "completion source head differs from repository snapshot",
                )
                assessments = assessment_record["completion_assessments"]
                matches = [assessment for assessment in assessments if assessment["finding"] == item["id"]]
                require(len(matches) == 1, "missing or duplicate issue completion assessment")
                assessment = matches[0]
                completion.validate(
                    item,
                    assessment_record,
                    assessment,
                    lambda atom: artifact(root, atom),
                    receipt["resolved"]["values"].get("final_review") is True,
                )
                if receipt["status"] in COMPLETED:
                    status = {
                        "state": assessment["source_status"],
                        "operational_status": assessment["operational_status"],
                        "run_id": receipt["run_id"],
                        "assessment": assessment,
                    }
            findings[key]["completion"] = status
            if item["id"] in no_delivery:
                dispositions[key] = no_delivery[item["id"]]
            else:
                dispositions.pop(key, None)
        for item in receipt["delivery_requirements"] if version == 1 else []:
            require(
                set(item)
                == {
                    "id",
                    "finding",
                    "repository",
                    "role",
                    "number",
                    "owner",
                    "reason",
                    "origin_identity",
                    "repository_identity",
                },
                "malformed required delivery",
            )
            origin, target = identity(item["origin_identity"]), identity(item["repository_identity"])
            require(
                item["role"] in {"primary", "companion"}
                and all(type(item[k]) is str and item[k].strip() for k in ("id", "finding", "owner", "reason"))
                and (item["number"] is None or type(item["number"]) is int and item["number"] > 0),
                "invalid required delivery",
            )
            finding = origin + ":" + item["finding"]
            require(finding in findings, "required delivery lacks canonical finding provenance")
            rename_key = (receipt["run_id"], (origin, item["finding"], item["id"]))
            if rename_key in renames:
                item = {**item, "id": renames[rename_key]}
            key = finding + ":" + item["id"]
            if key in requirements:
                prior = requirements[key]
                require(
                    all(prior[k] == item[k] for k in ("role", "origin_identity", "repository_identity"))
                    and (prior["number"] is None or prior["number"] == item["number"]),
                    "required delivery identity changed",
                )
            requirements[key] = item
        for settlement in receipt["external_deliveries"] if "external_deliveries" in receipt else []:
            declaration = settlement["declaration"]
            require(declaration in receipt["delivery_requirements"], "external settlement lacks original declaration")
            key = identity(declaration["origin_identity"]) + ":" + declaration["finding"] + ":" + declaration["id"]
            require(key in requirements and declaration == requirements[key], "external delivery identity changed")
            require(declaration["number"] in (None, settlement["number"]), "external settlement rebinds declared PR")
            if key in external and external[key][1]["status"] in COMPLETED and external[key][0]["status"] == "verified":
                require(
                    all(external[key][0][field] == settlement[field] for field in ("number", "head")),
                    "external completion identity changed",
                )
            external[key] = (settlement, receipt, root)
        for rid, record in receipt["records"].items():
            repo = repositories[rid]
            if "repository_identity" not in repo:
                if record["prs"]:
                    legacy.append(
                        {
                            "run_id": receipt["run_id"],
                            "repository": rid,
                            "reason": "legacy repository identity is unverified",
                        }
                    )
                continue
            target = identity(repo["repository_identity"])
            for pr in record["prs"]:
                require(
                    type(pr["number"]) is int and pr["number"] > 0 and revision(pr["head"]), "invalid PR identity/head"
                )
                key = (target, pr["number"])
                require(
                    pr["url"].casefold()
                    == f"https://{repo['repository_identity']['host']}/{repo['repository_identity']['name']}/pull/{pr['number']}".casefold(),
                    "PR URL/repository identity mismatch",
                )
                if pr.get("delivery_state") in {"merged-existing", "deferred-existing"}:
                    existing[key] = repo["repository_identity"]
                if (
                    pr.get("delivery_state") == "merged-primary"
                    and key in observations
                    and receipt["status"] in COMPLETED
                ):
                    prior = observations[key][0]
                    if prior.get("delivery_state") == "merged" and all(
                        pr[k] == prior[k] for k in ("head", "merge_commit")
                    ):
                        continue  # Keep the original hash-bound merge gate; never fabricate it on resume.
                observations[key] = (pr, receipt, root, rid)
    # Existing startup PRs have delivery provenance without inventing a finding.
    for (target, number), repository in existing.items():
        key = f"{target}:pull:{number}"
        requirements[key] = {
            "id": key,
            "finding": None,
            "role": "existing",
            "number": number,
            "repository_identity": repository,
            "origin_identity": repository,
            "owner": "review-and-repair",
            "reason": "existing startup PR delivery",
        }
    deliveries = []
    for key, item in requirements.items():
        finding = identity(item["origin_identity"]) + ":" + item["finding"] if item["finding"] is not None else None
        entry = {
            "id": key,
            "finding": finding,
            "role": item["role"],
            "repository_identity": item["repository_identity"],
            "number": item["number"],
            "owner": item["owner"],
            "state": "pending",
            "reason": item["reason"],
            "evidence": None,
        }
        observation = observations.get((identity(item["repository_identity"]), item["number"]))
        settled = external.get(key)
        if settled is not None and settled[1]["status"] in COMPLETED and settled[0]["status"] == "verified":
            proof, receipt, root = settled
            provider = proof["provider"]
            target = item["repository_identity"]
            require(
                type(proof["number"]) is int
                and proof["number"] > 0
                and revision(proof["head"])
                and provider["number"] == proof["number"]
                and provider["head"] == proof["head"]
                and provider["base_repository"].casefold() == target["name"].casefold()
                and provider["url"].casefold()
                == f"https://{target['host']}/{target['name']}/pull/{proof['number']}".casefold()
                and provider["state"] == "closed"
                and provider["merged"] is True
                and provider["draft"] is False
                and revision(provider["merge_commit"]),
                "external completion lacks exact merged provider evidence",
            )
            entry.update(
                number=proof["number"],
                state="externally-completed",
                reason="External delivery completion verified separately; no new merge approval or installation claim",
                evidence={
                    "run_id": receipt["run_id"],
                    "head": proof["head"],
                    "merge_commit": provider["merge_commit"],
                    "url": provider["url"],
                    "completion_report": artifact(root, proof["report"]),
                },
            )
        elif settled is not None:
            entry["reason"] = "external completion remains unverified: " + settled[0]["reason"]
        elif observation is None:
            entry["reason"] = "required delivery has no recorded PR evidence: " + item["reason"]
        else:
            pr, receipt, root, rid = observation
            relation = "issue_ids" if item["role"] == "primary" else "companion_issue_ids"
            require(
                item["role"] == "existing" or item["finding"] in pr.get(relation, []),
                "required delivery PR has wrong canonical relationship",
            )
            entry["reason"] = "review-and-repair must finish delivery and exact-head evidence"
            if "reason" in pr:
                entry["reason"] = pr["reason"]
            if receipt["status"] not in COMPLETED:
                entry["reason"] = "interrupted resident run; reconcile uncertain effects before retry"
            elif (
                receipt.get("delivery_contract_version") == 1
                and pr.get("delivery_state") in {"merged", "merged-existing"}
                and "final_review" in pr
                and ("test_evidence" in pr or "merge_gate" in pr)
            ):
                review = pr["final_review"]
                require(
                    review["head"] == pr["head"] and review["approved"] is True and revision(pr["merge_commit"]),
                    "stale or incomplete exact-head merge evidence",
                )
                evidence = {
                    "run_id": receipt["run_id"],
                    "reviewed_head": review["head"],
                    "tested_head": pr["head"],
                    "merge_commit": pr["merge_commit"],
                    "url": pr["url"],
                    "review_report": artifact(root, review["report"]),
                }
                if "test_evidence" in pr:
                    evidence["gate_report"] = artifact(root, pr["test_evidence"])
                else:  # Receipts recorded before the launcher read merges of any kind from the provider.
                    gate = pr["merge_gate"]
                    require(
                        gate["head"] == pr["head"]
                        and revision(gate["base_head"])
                        and all(
                            gate[k] is True
                            for k in ("tests_passed", "dependencies_ready", "base_reassessed", "expected_head_guard")
                        ),
                        "stale or incomplete exact-head merge evidence",
                    )
                    evidence.update(base_head=gate["base_head"], gate_report=artifact(root, gate["report"]))
                entry.update(
                    state="source-verified",
                    reason="Release must validate scope/current provider state and record target verification",
                    evidence=evidence,
                )
            else:
                entry["reason"] = "merge/readiness evidence is unverified; " + entry["reason"]
        deliveries.append(entry)
    for finding in findings.values():
        required = [item for item in deliveries if item["finding"] == finding["id"]]
        primary = [item for item in required if item["role"] == "primary"]
        finding["state"] = (
            "source-verified"
            if primary and all(item["state"] in {"source-verified", "externally-completed"} for item in required)
            else "pending"
        )
        finding["reason"] = (
            "Release verification remains separate"
            if finding["state"] == "source-verified"
            else "required deliveries or their evidence remain pending"
        )
        if not primary:
            finding["reason"] = (
                "complete required delivery set was not declared; review-and-repair must declare primary/companions"
            )
        if not required and finding["id"] in dispositions:
            finding.update(
                state="not-actionable",
                reason=dispositions[finding["id"]]["reason"],
                disposition_evidence=dispositions[finding["id"]],
            )
    result = {
        "schema_version": 1,
        "completion_contract_version": 1,
        "kind": "review-delivery",
        "sources": sources,
        "findings": sorted(findings.values(), key=lambda x: x["id"]),
        "deliveries": sorted(deliveries, key=lambda x: x["id"]),
        "unverified_legacy": legacy,
    }
    if corrections:
        result["corrections"] = corrections
    return result


def validate(value):
    require(
        value["schema_version"] == 1 and value["kind"] == "review-delivery", "unsupported delivery export version/kind"
    )
    require(
        type(value.get("completion_contract_version")) is int and value["completion_contract_version"] == 1,
        "legacy or unsupported export has unknown completion; regenerate from retained receipts",
    )
    for source in value["sources"]:
        require(sha(Path(source["path"])) == source["sha256"], "source receipt hash mismatch")
    corrections = value["corrections"] if "corrections" in value else []
    require(type(corrections) is list, "invalid correction references")
    for correction in corrections:
        require(
            type(correction) is dict
            and set(correction) == {"path", "sha256"}
            and sha(Path(correction["path"])) == correction["sha256"],
            "correction hash/path mismatch",
        )
    require(
        export([source["path"] for source in value["sources"]], [item["path"] for item in corrections]) == value,
        "delivery export differs from source receipts",
    )
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    exporter = sub.add_parser("export")
    exporter.add_argument("receipts", nargs="*")
    exporter.add_argument(
        "--correction", action="append", default=[], help="explicit hash-bound delivery label correction JSON"
    )
    sub.add_parser("validate").add_argument("export")
    args = parser.parse_args()
    try:
        value = (
            export(args.receipts, args.correction)
            if args.command == "export"
            else validate(json.loads(Path(args.export).read_text()))
        )
        print(json.dumps(value, indent=2, sort_keys=True))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({"status": "error", "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
