# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Read a pull request before it is marked ready or merged, and print the one command to run.

Both checks only read the provider. The agent runs the printed command; record reads the result back.
"""

import re

PASSING = ("success", "neutral", "skipped")
UNMERGEABLE = ("blocked", "behind", "dirty")


def target(cycle, request, fields, optional=frozenset()):
    required = {"op", "repository", "number", "expected_head"} | fields
    cycle.require(
        required <= set(request) <= required | optional,
        f"{request['op']} takes repository, number, expected_head"
        + "".join(f", {field}" for field in sorted(fields))
        + "".join(f" and optional {field}" for field in sorted(optional)),
    )
    cycle.require(type(request["number"]) is int and request["number"] > 0, "invalid PR number")
    cycle.require(
        type(request["expected_head"]) is str
        and re.fullmatch(r"[0-9a-f]{40,64}", request["expected_head"]) is not None,
        "expected_head must be the full commit SHA",
    )
    repo = cycle.repository(request["repository"])
    cycle.require(cycle.receipt["repair"]["permission"] == "authorized", "PR outcomes require authorized repair owner")
    cycle.require_repair_repository(request["repository"])
    # gh accepts [HOST/]OWNER/REPO; the host is always stated so the command cannot reach another provider.
    slug = repo["repository_identity"]["host"] + "/" + repo["repository_identity"]["name"]
    return repo, repo["configuration"]["values"]["remote"], slug


def compare(actual, expected):
    return [
        {"field": field, "expected": value, "actual": actual[field]}
        for field, value in expected.items()
        if actual[field] != value
    ]


def identity(cycle, repo, pr):
    try:
        cycle.verify_delivery_identity(repo, pr)
    except ValueError:
        return [
            {"field": "repository", "expected": repo["repository_identity"]["name"], "actual": pr["base_repository"]}
        ]
    return []


def reply(differs, command, verified, note=None):
    if differs:
        return {"status": "stop", "differs": differs}
    return {"status": "go", "command": command, "verified": verified, **({"note": note} if note is not None else {})}


def ready(cycle, request):
    repo, remote, slug = target(cycle, request, set())
    number, head = request["number"], request["expected_head"]
    live = [pr for pr in cycle.provider.open_prs(remote) if pr["number"] == number]
    if not live:
        return reply([{"field": "state", "expected": "open", "actual": "not open"}], None, None)
    pr = live[0]
    # A branch in another repository belongs to another owner; this run promotes only its own repository's branches.
    differs = identity(cycle, repo, pr) + compare(
        pr, {"head": head, "base_ref": repo["base_ref"], "head_repository": pr["base_repository"], "draft": True}
    )
    return reply(differs, f"gh pr ready {number} --repo {slug}", {"head": head, "base_ref": pr["base_ref"]})


def merge(cycle, request):
    repo, remote, slug = target(cycle, request, {"test_evidence", "review"}, {"tested_base"})
    cycle.require(
        cycle.mode != "intake" and cycle.values["delivery"] == "merge",
        "merged delivery requires explicit merge authority",
    )
    number, head = request["number"], request["expected_head"]
    for field in ("test_evidence", "review"):
        cycle.artifact(request[field])
    pr = cycle.provider.merged_pr(remote, number)
    state = cycle.provider.head_state(remote, head, repo["base_ref"])
    not_passed = [check for check in state["checks"] if check["state"] not in PASSING]
    differs = identity(cycle, repo, pr) + compare(
        pr,
        {
            "state": "open",
            "merged": False,
            "draft": False,
            "head": head,
            "base_ref": repo["base_ref"],
            "mergeable": True,
        },
    )
    # The provider reports blocked while a required check is failing or pending;
    # a check it does not require never stops.
    if pr["mergeable_state"] in UNMERGEABLE:
        differs.append(
            {
                "field": "mergeable_state",
                "expected": "none of " + ", ".join(UNMERGEABLE),
                "actual": pr["mergeable_state"],
                "checks_not_passed": not_passed,
            }
        )
    note = None
    if "tested_base" in request and request["tested_base"] != state["default_head"]:
        note = f"default branch moved from tested base {request['tested_base']} to {state['default_head']}"
    return reply(
        differs,
        f"gh pr merge {number} --repo {slug} --squash --delete-branch --match-head-commit {head}",
        {
            "head": head,
            "base_ref": pr["base_ref"],
            "default_head": state["default_head"],
            "mergeable_state": pr["mergeable_state"],
            "checks": len(state["checks"]),
            "checks_not_passed": not_passed,
        },
        note,
    )
