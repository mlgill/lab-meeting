# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""One boundary per configured review, sharing the cycle's pinned receipt and ledger."""

import subprocess
from pathlib import PurePosixPath

LANES = ("regular", "architecture")


def plan(policy, ledger):
    history = ledger.get("architecture", {})
    turn = history.get("turn", 0) + 1
    groups = policy["groups"]
    candidates = []
    for name, group in groups.items():
        prior = history.get("groups", {}).get(name, {})
        if prior.get("focus") != group["focus"] or prior.get("repositories") != group["repositories"]:
            prior = {}
        wait = turn - prior.get("attempt", 0)
        age = turn - prior.get("completed", 0)
        # The oldest previously traced subsystem is the next revisit candidate. Cap its bonus
        # so a retired path cannot monopolize the rotation.
        if prior.get("coverage"):
            age += min(len(groups), prior["completed"] - prior["coverage"][0]["turn"])
        entries = [ledger["repositories"][rid] for rid in group["repositories"] if rid in ledger["repositories"]]
        pending = any(r["pending"] or r["retry_required"] or r["awaiting_prs"] for r in entries)
        # Bounded bonuses. Oldest overdue attempt always wins, even after repeated failures elsewhere.
        score = (
            age + group["complexity"] + 2 * pending + 3 * bool(prior.get("impact")) + 3 * bool(prior.get("unsettled"))
        )
        overdue = wait if wait >= len(groups) + 1 else 0
        candidates.append(((overdue, not prior, score, wait), name, prior))
    rank, name, prior = max(sorted(candidates, key=lambda item: item[1]), key=lambda item: item[0])
    return {"turn": turn, "group": name, **groups[name], "score": rank[2], "prior": prior, "reservations": {}}


def snapshot(cycle, request):
    require = cycle.require
    rotation = cycle.receipt["architecture"]
    require(not cycle.receipt["selection_frozen"] and "snapshot" not in rotation, "snapshot already frozen")
    members = request["members"]
    require(set(members) == set(rotation["repositories"]), "review every repository in the chosen boundary")
    for key in ("impact", "unsettled"):
        require(
            request[key] is None or (type(request[key]) is str and request[key].strip()), f"give {key} evidence or null"
        )
    for rid, item in members.items():
        repo = cycle.repository(rid)
        fields = {
            "head",
            "subsystem",
            "entrypoint",
            "callers",
            "contract",
            "invariant",
            "implementations",
            "canonical_owner",
            "peer",
        }
        require(
            type(item) is dict and set(item) == fields and all(type(v) is str and v.strip() for v in item.values()),
            "incomplete snapshot evidence",
        )
        require(repo["preparation"] == "ready" and item["head"] == repo["head"], "snapshot requires refreshed HEAD")
        require(item["peer"] in members and item["peer"] != rid, "trace a peer in the chosen boundary")
        path = PurePosixPath(item["entrypoint"])
        require(
            not path.is_absolute()
            and ".." not in path.parts
            and path.parts
            and cycle.provider.source_file(repo, str(path)),
            "entrypoint must be a file at the reviewed HEAD",
        )
    connected = {rotation["repositories"][0]}
    for _ in members:
        for rid, item in members.items():
            if rid in connected or item["peer"] in connected:
                connected.update((rid, item["peer"]))
    require(connected == set(members), "snapshot must connect all members")
    rotation["snapshot"] = {k: request[k] for k in ("members", "impact", "unsettled")}
    cycle.save()
    return {"status": "snapshot-recorded", "group": rotation["group"]}


def validate_root(cycle, item):
    require = cycle.require
    rotation = cycle.receipt["architecture"]
    lane = item.get("lane")
    rid = item["repository"]
    require(
        lane in LANES and type(item["id"]) is str and item["id"].strip() == item["id"] and item["id"],
        "give a stable root id and lane",
    )
    if lane == "architecture":
        require(
            rid in rotation["repositories"] and "snapshot" in rotation,
            "architecture requires selected snapshot evidence",
        )
    root = item["id"]
    for state in cycle.receipt["repositories"].values():
        for pending in state["prior_pending"]:
            numbers = set(pending.get("existing_issue_numbers", [])) | set(pending.get("new_issue_numbers", []))
            referenced = set(item.get("existing_issue_numbers", [])) | set(item.get("new_issue_numbers", []))
            if state["id"] == rid and numbers & referenced:
                require(root == pending["id"], "retain the pending provider issue's root")
            if root == pending["id"]:
                # Pre-rotation pending items belong to the original regular allowance.
                original = pending["lane"] if "lane" in pending else "regular"
                require(state["id"] == rid and original == lane, "retain pending root owner and lane")
                require(numbers <= referenced, "retain pending provider issue references")
                if "architecture_group" in pending:
                    require(
                        pending["architecture_group"] == rotation["group"],
                        "return to the original architecture boundary",
                    )
    if root in rotation["reservations"]:
        reservation = rotation["reservations"][root]
        require(
            reservation["repository"] == rid and reservation["lane"] == lane,
            "filing and repair must share root owner and lane",
        )


def account(cycle, items, limit):
    require = cycle.require
    counts = dict.fromkeys(LANES, 0)
    for item in items:
        validate_root(cycle, item)
        counts[item["lane"]] += 1
    for lane, settings in zip(LANES, (cycle.values, cycle.values["architecture"]), strict=True):
        require(counts[lane] <= settings[limit], f"global {lane} {limit} exceeded")
    return counts


def reserve(cycle, request):
    require = cycle.require
    rotation = cycle.receipt["architecture"]
    require(not cycle.receipt["selection_frozen"], "reserve before selection")
    require(cycle.repository(request["repository"])["preparation"] == "ready", "unprepared filing owner")
    reservations = rotation["reservations"]
    require(request["id"] not in reservations, "duplicate filing root")
    item = {k: request[k] for k in ("id", "repository", "lane")}
    counts = account(cycle, [*reservations.values(), item], "max_filed_issues")
    reservations[item["id"]] = item
    cycle.save()
    return {"status": "reserved", "filings": counts}


def bind_filings(cycle, request):
    rotation = cycle.receipt["architecture"]
    roots = request.get("filing_numbers", {})
    cycle.require(
        type(roots) is dict and set(roots) == set(rotation["reservations"]), "account for each filing reservation"
    )
    linked = {}
    for root, number in roots.items():
        rid = rotation["reservations"][root]["repository"]
        repo = cycle.repository(rid)
        if number is None:
            continue
        cycle.require(
            type(number) is int
            and (rid, number) not in linked
            and number
            in {i["number"] for i in repo.get("latest_open_issues", [])} - {i["number"] for i in repo["open_issues"]},
            "refresh and bind a unique new provider issue",
        )
        linked[rid, number] = root
    for issue in request["issues"]:
        root = issue["id"]
        numbers = issue.get("new_issue_numbers", [])
        cycle.require(root not in roots or roots[root] in numbers, "link selected filing to its provider issue")
        cycle.require(
            all(linked.get((issue["repository"], n), root) == root for n in numbers),
            "filing and repair must share root",
        )
    return roots


def verify_filings(cycle, request):
    rotation = cycle.receipt["architecture"]
    owned = {
        k: n
        for k, n in rotation["filing_numbers"].items()
        if rotation["reservations"][k]["repository"] == request["repository"]
    }
    cycle.require(
        {n for n in owned.values() if n is not None} == set(request["filed_issues"]),
        "record every bound filing exactly once",
    )
    pending = {item["id"] for item in request["deferred_findings"]} | set(request["pending"])
    cycle.require(all(n is not None or k in pending for k, n in owned.items()), "carry failed filings forward")


def carry_forward(cycle, rid, record, pending):
    """Preserve the identity of unselected filings even when only the provider backlog mentions them."""
    rotation = cycle.receipt["architecture"]
    waiting = {item["number"] for item in record["issue_backlog"] if item["status"] == "pending"}
    selected = {item["id"] for item in cycle.receipt["selected_issues"]}
    for root, number in rotation["filing_numbers"].items():
        reservation = rotation["reservations"][root]
        if reservation["repository"] != rid or number not in waiting or root in selected:
            continue
        if root not in pending:
            issue = next(item for item in record["issue_snapshot"] if item["number"] == number)
            pending[root] = {**reservation, "summary": issue["title"]}
        pending[root]["new_issue_numbers"] = [number]
    for item in pending.values():
        if item.get("lane") == "architecture" and "architecture_group" not in item:
            item["architecture_group"] = rotation["group"]


def _has_carryover(record):
    return (
        any(item["status"] == "pending" for item in record["issue_backlog"])
        or bool(record["deferred_findings"])
        or bool(record["pending"])
        or any(item["status"] == "deferred" for item in record["issues"])
    )


def _checks_complete(cycle, repo):
    if "checks" not in repo["configuration"]["values"]:
        return True
    try:
        results = cycle.verify_checks(repo, deferred=False)
        coverage = cycle.check_coverage(repo, results)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return False
    return coverage is not None and all(item["state"] == "passed" for item in coverage)


def _member_complete(cycle, rid, record, member):
    repo = cycle.receipt["repositories"][rid]
    return (
        repo["preparation"] == "ready"
        and "finish_provider_error" not in repo
        and record.get("reviewed_head") == repo["head"] == member["head"]
        and set(record["reports"]) == set(cycle.required_reports(repo))
        and _checks_complete(cycle, repo)
        and (record["status"] != "deferred" or _has_carryover(record))
    )


def finish(cycle, ledger):
    rotation = cycle.receipt["architecture"]
    history = ledger.setdefault("architecture", {"turn": 0, "groups": {}})
    if history["turn"] + 1 != rotation["turn"]:
        rotation["result"] = "superseded"
        return False
    history["turn"] = rotation["turn"]
    entry = {
        **rotation["prior"],
        **{key: rotation[key] for key in ("focus", "repositories")},
        "attempt": history["turn"],
    }
    history["groups"][rotation["group"]] = entry
    records = {rid: cycle.receipt["records"][rid] for rid in rotation["repositories"]}
    # Credit the architecture snapshot when every group member completed verified coverage at its
    # refreshed HEAD and no group filing failed; ordinary incremental carryover stays separate.
    filings_complete = all(
        number is not None
        for root, number in rotation.get("filing_numbers", {}).items()
        if rotation["reservations"][root]["repository"] in records
    )
    complete = (
        "snapshot" in rotation
        and filings_complete
        and all(
            _member_complete(cycle, rid, record, rotation["snapshot"]["members"][rid])
            for rid, record in records.items()
        )
    )
    rotation["result"] = "completed" if complete else "deferred"
    if complete:
        coverage = {
            (item["repository"], item["subsystem"], item["entrypoint"]): item for item in entry.get("coverage", [])
        }
        for rid, member in rotation["snapshot"]["members"].items():
            key = (rid, member["subsystem"], member["entrypoint"])
            coverage[key] = {
                "repository": rid,
                "subsystem": key[1],
                "entrypoint": key[2],
                "head": member["head"],
                "turn": history["turn"],
                "run_id": cycle.run_id,
            }
        entry.update(
            rotation["snapshot"],
            coverage=sorted(coverage.values(), key=lambda item: (item["turn"], item["repository"], item["entrypoint"])),
            completed=history["turn"],
            run_id=cycle.run_id,
            reports={rid: r["reports"] for rid, r in records.items()},
        )
    return complete
