# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Read issue and PR eligibility immediately before repair, publication and reconciliation.

These checks only read the provider. The agent runs the printed command and record reads the result back.
"""

import re

PASSING = ("success", "neutral", "skipped")
UNMERGEABLE = ("blocked", "behind", "dirty")
STATUS_LABELS = {"ready", "consideration", "blocked"}
UNCLASSIFIED = "classification-needed"
CONTEXT = re.compile(
    r"^\s*(?:[-*]\s*)?(?:out[- ]of[- ]scope|background|historical|unrelated|not addressed|context only|see also)\s*:",
    re.I,
)
IMPLEMENTATION = re.compile(
    r"^\s*(?:[-*]\s*)?(?:refs?|fix(?:es|ed)?|close[sd]?|resolve[sd]?|implements?|addresses|depends on)\b\s*:?\s+",
    re.I,
)


def label_names(issue):
    labels = issue.get("labels")
    if type(labels) is not list or not all(
        type(item) is dict and type(item.get("name")) is str and item["name"].strip() for item in labels
    ):
        return None
    return sorted(item["name"] for item in labels)


def status(issue):
    labels = issue.get("labels")
    if type(labels) is not list:
        return UNCLASSIFIED
    managed = [name.casefold() for name in labels if name.casefold() in STATUS_LABELS]
    return managed[0] if len(managed) == 1 else UNCLASSIFIED


def issue_key(host, slug, number):
    return f"{host}/{slug}#{number}".casefold()


def remember_snapshots(cycle, rid, repo):
    """An issue observed on hold stays held for this run, even after refresh or resumption."""
    identity = repo["repository_identity"]
    snapshots = [repo["open_issues"]]
    start = cycle.receipt["repair"].get("start_issues")
    if start and rid in start:
        snapshots.append(start[rid])
    if "latest_open_issues" in repo:
        snapshots.append(repo["latest_open_issues"])
    for issues in snapshots:
        for item in issues:
            value = status(item)
            if value != "ready":
                key = issue_key(identity["host"], identity["name"], item["number"])
                cycle.receipt["issue_holds"].setdefault(key, value)


def statuses(cycle, repo):
    identity = repo["repository_identity"]
    issues = repo["latest_open_issues"] if "latest_open_issues" in repo else repo["open_issues"]
    result = []
    for item in issues:
        key = issue_key(identity["host"], identity["name"], item["number"])
        held = cycle.receipt["issue_holds"].get(key)
        result.append({"number": item["number"], "status": held if held else status(item)})
    return result


def require_no_hold(cycle, host, slug, number):
    hold = cycle.receipt["issue_holds"].get(issue_key(host, slug, number))
    cycle.require(hold is None, f"{slug}#{number} is {hold}; defer work")


def eligible(cycle, issue, host, slug):
    key = issue_key(host, slug, issue["number"])
    holds = cycle.receipt["issue_holds"]
    value = status(issue)
    if value != "ready" and key not in holds:
        # The failed request ends this process. Persist a live hold before the caller retries.
        holds[key] = value
        cycle.save()
    require_no_hold(cycle, host, slug, issue["number"])


def text_links(identity, text):
    """GitHub closing links omit plain 'Refs #123'. Read conventional references on the same host."""
    host = re.escape(identity["host"])
    slug = identity["name"].casefold()
    expression = re.compile(
        rf"(?<![\w/])(?:(?:https?://)?{host}/([\w.-]+/[\w.-]+)/issues/|(?:([\w.-]+/[\w.-]+))?#)([0-9]+)\b",
        re.I | re.ASCII,
    )
    binding, references = set(), set()
    # Dependabot embeds upstream changelog links whose visible #N belongs to the linked repository.
    text = re.sub(
        r'<a href="https://(?:redirect\.)?github\.com/([\w.-]+/[\w.-]+)/(?:[^"/\s]+/)*(?:pull|issues)/([0-9]+)">#\2</a>',
        r"\1#\2",
        text,
        flags=re.I | re.ASCII,
    )
    for line in text.splitlines():
        if CONTEXT.match(line):
            continue
        prefix = IMPLEMENTATION.match(line)
        target = binding if prefix and expression.match(line, prefix.end()) else references
        for url, qualified, number in expression.findall(line):
            name = (url or qualified or slug).casefold()
            if name.split("/")[0] == slug.split("/")[0]:
                target.add((name, int(number)))
    return binding, references


def check_links(cycle, identity, explicit, binding, references, *, merged):
    """Explicit and provider links require issues. Text lines can also name a PR or historical issue."""
    host = identity["host"]
    active = set()
    for slug, number in sorted(explicit | binding | references):
        must_be_issue = (slug, number) in explicit
        strict = must_be_issue or (slug, number) in binding
        item = cycle.provider.reference(host, slug, number)
        require_no_hold(cycle, host, slug, number)
        if item is None:
            cycle.require(not must_be_issue, f"{slug}#{number} is a PR, expected an issue")
            continue
        if item["state"] == "closed" and not strict and item["labels"] is not None:
            if not STATUS_LABELS.intersection(label.casefold() for label in item["labels"]):
                continue
        eligible(cycle, item, host, slug)
        if item["state"] == "open":
            active.add((slug, number))
        cycle.require(not strict or merged or item["state"] == "open", f"{slug}#{number} is closed")
    return active


def selection(cycle, finding, *, merged):
    repo = cycle.repository(finding["repository"])
    identity = repo["repository_identity"]
    slug = identity["name"].casefold()
    required = {
        (slug, number)
        for key in ("existing_issue_numbers", "new_issue_numbers")
        if key in finding
        for number in finding[key]
    }
    binding, references = text_links(identity, finding["id"] + "\n" + finding["summary"])
    active = check_links(cycle, identity, required, binding, references, merged=merged)
    cycle.require(
        {link for link in active if link[0] == slug} <= required,
        "include referenced open issues in existing_issue_numbers or new_issue_numbers",
    )
    return required


def authorize(cycle, repo, issue_ids, pr):
    """Check destination before a mutation. The later record accepts explicit companion delivery evidence."""
    number = pr["number"] if pr is not None else None
    permitted = {item["id"] for item in cycle.receipt["selected_issues"] if item["repository"] == repo["id"]}
    permitted.update(
        entry["finding"]
        for entry in cycle.receipt["delivery_requirements"]
        if entry["role"] == "companion"
        and entry["repository_identity"] == repo["repository_identity"]
        and entry["repository"] == repo["id"]
        and entry["number"] == number
        and any(
            item["id"] == entry["finding"]
            and cycle.repository(item["repository"])["repository_identity"] == entry["origin_identity"]
            for item in cycle.receipt["selected_issues"]
        )
    )
    cycle.require(set(issue_ids) <= permitted, "require local finding or declared companion for this destination")
    check_scope(cycle, repo, issue_ids, pr, merged=False)


def check_scope(cycle, repo, issue_ids, pr, *, merged):
    selected = {item["id"]: item for item in cycle.receipt["selected_issues"]}
    cycle.require(
        cycle.receipt["selection_frozen"] and len(issue_ids) == len(set(issue_ids)) and set(issue_ids) <= set(selected),
        "require frozen, unique selected issue IDs",
    )
    required = set()
    for key in issue_ids:
        required.update(selection(cycle, selected[key], merged=merged))
    if pr is None:
        cycle.require(issue_ids, "new work requires selected issue IDs")
        return
    startup = [item for item in repo["open_prs"] if item["number"] == pr["number"]]
    cycle.require(
        issue_ids or (startup and startup[0]["head"] == pr["head"]), "empty issue_ids requires an exact startup PR"
    )
    declared = {
        entry["finding"]
        for entry in cycle.receipt["delivery_requirements"]
        if entry["repository"] == repo["id"] and entry["number"] == pr["number"]
    }
    cycle.require(declared <= set(issue_ids), "missing declared delivery finding")
    identity = repo["repository_identity"]
    title, body, closing = cycle.provider.pr_links(repo["configuration"]["values"]["remote"], pr["number"], pr["head"])
    binding, references = text_links(identity, title + "\n" + body)
    cycle.require(required <= closing | binding, "preserve selected issue links on the PR for delivery")
    for item in startup:
        prior, incidental = text_links(identity, item["title"] + "\n" + (item["body"] or ""))
        references.update(incidental)
        binding.update(prior)
    check_links(cycle, identity, closing - required, binding - required, references - required, merged=merged)


def repair(cycle, request):
    rid = request["repository"]
    cycle.require_repair_repository(rid)
    repo = cycle.repository(rid)
    pr = None
    if "number" in request:
        repo, remote, _ = target(cycle, request, {"issue_ids"})
        pr = next((item for item in cycle.provider.open_prs(remote) if item["number"] == request["number"]), None)
        cycle.require(
            pr
            and pr["head"] == request["expected_head"]
            and pr["base_ref"] == repo["base_ref"]
            and pr["head_repository"] == pr["base_repository"],
            "PR missing or changed",
        )
        cycle.verify_delivery_identity(repo, pr)
    else:
        cycle.require(set(request) == {"op", "repository", "issue_ids"}, "unexpected repair-check fields")
    authorize(cycle, repo, request["issue_ids"], pr)
    return {"status": "go", "repository": rid, "issue_ids": request["issue_ids"]}


def reconcile(cycle, request):
    rid, number = request["repository"], request["number"]
    state = cycle.receipt["reconciliation"]
    cycle.require("artifact" in state and rid not in state["records"], "require an unfinished frozen reconciliation")
    frozen = state["repositories"][rid]["issues"]
    cycle.require(type(number) is int and number in {item["number"] for item in frozen}, "not a frozen issue")
    identity = cycle.repository(rid)["repository_identity"]
    slug = identity["name"]
    eligible(cycle, next(item for item in frozen if item["number"] == number), identity["host"], slug)
    check_links(cycle, identity, {(slug.casefold(), number)}, set(), set(), merged=False)
    return {"status": "go", "repository": rid, "number": number}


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
    repo, remote, slug = target(cycle, request, {"issue_ids"})
    number, head = request["number"], request["expected_head"]
    live = [pr for pr in cycle.provider.open_prs(remote) if pr["number"] == number]
    if not live:
        return reply([{"field": "state", "expected": "open", "actual": "not open"}], None, None)
    pr = live[0]
    # A branch in another repository belongs to another owner; this run promotes only its own repository's branches.
    differs = identity(cycle, repo, pr) + compare(
        pr, {"head": head, "base_ref": repo["base_ref"], "head_repository": pr["base_repository"], "draft": True}
    )
    if not differs:
        authorize(cycle, repo, request["issue_ids"], pr)
    return reply(differs, f"gh pr ready {number} --repo {slug}", {"head": head, "base_ref": pr["base_ref"]})


def merge(cycle, request):
    repo, remote, slug = target(cycle, request, {"issue_ids", "test_evidence", "review"}, {"tested_base"})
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
    if not differs:
        authorize(cycle, repo, request["issue_ids"], pr)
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
