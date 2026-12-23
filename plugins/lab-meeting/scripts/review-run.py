# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Validate one explicit review configuration and preview a local run; never execute it."""

import argparse
import copy
import hashlib
import importlib.util
import json
import platform
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_spec = importlib.util.spec_from_file_location("review_check", Path(__file__).with_name("review-check.py"))
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)


PERSONAS = {
    "lab-technician",
    "structural-review",
    "research-code-review",
    "scientific-validity-review",
    "testing-integration-review",
    "operational-outcome-review",
}
# Starts from declared outcome sources instead of a diff; requires them in configuration.
OUTCOME_PERSONA = "operational-outcome-review"
# Host applications named in references/assistant-adapters.md.
HOST_APPLICATIONS = {"codex", "claude", "antigravity"}
DELIVERIES = {"review", "fix", "commit", "pr", "merge"}
RUN_KEYS = {"personas", "scope", "delivery", "max_issues", "max_prs", "max_filed_issues", "final_review"}
CYCLE_KEYS = {"selection", "refresh", "architecture"}
MODEL_ROLES = {"reviewer", "implementer", "organizer", "investigator", "comprehension-reader"}
MODEL_FIELDS = {"model", "reasoning_effort"}
REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}


class ConfigError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ConfigError(message)


def table(value, allowed, required, label):
    require(type(value) is dict, f"{label}: expected table")
    require(not set(value) - allowed, f"{label}: unknown keys: {sorted(set(value) - allowed)}")
    require(not required - set(value), f"{label}: missing keys: {sorted(required - set(value))}")


def string(value, label):
    require(type(value) is str and bool(value.strip()), f"{label}: expected nonempty string")


def strings(value, label, nonempty=True):
    require(type(value) is list, f"{label}: expected array of strings")
    for item in value:
        string(item, label)
    require(not nonempty or bool(value), f"{label}: expected at least one item")
    require(len(value) == len(set(value)), f"{label}: duplicate values")


def personas(value, label):
    strings(value, label)
    require(not set(value) - PERSONAS, f"{label}: unknown personas: {sorted(set(value) - PERSONAS)}")


def validate_outcome_sources(value, label):
    """Evidence an outcome review may read: files and explicitly read-only commands. Nothing is run here."""
    table(value, {"window_days", "paths", "commands"}, {"window_days"}, label)
    require(
        type(value["window_days"]) is int and value["window_days"] > 0,
        f"{label}.window_days: expected positive integer",
    )
    require("paths" in value or "commands" in value, f"{label}: expected paths or commands")
    seen = set()
    for group, allowed in (("paths", {"id", "path"}), ("commands", {"id", "argv", "read_only"})):
        if group not in value:
            continue
        entries = value[group]
        require(type(entries) is list and bool(entries), f"{label}.{group}: expected nonempty array of tables")
        for index, entry in enumerate(entries):
            location = f"{label}.{group}[{index}]"
            table(entry, allowed, allowed, location)
            string(entry["id"], f"{location}.id")
            require(
                re.fullmatch(r"[a-z0-9][a-z0-9-]*", entry["id"]) is not None,
                f"{location}.id: expected lowercase letters, digits and hyphens",
            )
            require(entry["id"] not in seen, f"{label}: duplicate source id: {entry['id']}")
            seen.add(entry["id"])
            if group == "paths":
                string(entry["path"], f"{location}.path")
                require(Path(entry["path"]).is_absolute(), f"{location}.path: expected absolute path")
                require("**" not in entry["path"], f"{location}.path: recursive ** wildcard is not supported")
            else:
                require(
                    type(entry["argv"]) is list and bool(entry["argv"]),
                    f"{location}.argv: expected nonempty array of strings",
                )
                for item in entry["argv"]:
                    string(item, f"{location}.argv")
                require(
                    entry["read_only"] is True,
                    f"{location}.read_only: expected explicit true; only declared read-only commands may run",
                )


def read_registry(config_path, filename):
    """Validate the declared provider catalog. Never pass unrelated job metadata into a run."""
    string(filename, "model_registry")
    require(Path(filename).name == filename and filename.endswith(".json"), "model_registry: expected JSON filename")
    path = config_path.with_name(filename)
    require(path.is_file() and not path.is_symlink(), "model_registry: expected adjacent JSON file")

    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "model_registry: duplicate JSON key")
        return result

    content = path.read_bytes()
    try:
        registry = json.loads(content, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError("model_registry: invalid JSON file") from error
    keys = {"version", "shared_host", "catalog", "choices", "profiles", "jobs"}
    table(registry, keys, keys, "model_registry")
    require(type(registry["version"]) is int and registry["version"] == 1, "model_registry: unsupported version")
    host_application(registry["shared_host"], "shared_host")
    catalog = registry["catalog"]
    table(catalog, HOST_APPLICATIONS, HOST_APPLICATIONS, "catalog")
    for provider, models in catalog.items():
        require(type(models) is dict and models, f"catalog.{provider}: expected model table")
        for model, efforts in models.items():
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model), "catalog: invalid model identifier")
            strings(efforts, f"catalog.{provider}.{model}")
            require(set(efforts) <= REASONING_EFFORTS, f"catalog.{provider}.{model}: invalid effort")
    for key in ("choices", "profiles", "jobs"):
        require(type(registry[key]) is dict, f"{key}: expected table")
    for name, choice in registry["choices"].items():
        string(name, "choice")
        keys = MODEL_FIELDS | {"provider"}
        table(choice, keys, keys, f"choices.{name}")
        for key in keys:
            string(choice[key], f"choices.{name}.{key}")
        host_application(choice["provider"], f"choices.{name}.provider")
        models = catalog[choice["provider"]]
        require(
            choice["model"] in models and choice["reasoning_effort"] in models[choice["model"]],
            f"choices.{name}: model and effort must be listed for this provider",
        )
    for name, routes in registry["profiles"].items():
        string(name, "profile")
        table(routes, HOST_APPLICATIONS, set(), f"profiles.{name}")
        require(bool(routes), f"profiles.{name}: expected at least one route")
        for provider, choice in routes.items():
            string(choice, f"profiles.{name}.{provider}")
            require(
                choice in registry["choices"] and registry["choices"][choice]["provider"] == provider,
                f"profiles.{name}.{provider}: missing or cross-provider choice",
            )
    return {
        "path": str(path),
        "sha256": hashlib.sha256(content).hexdigest(),
        "shared_host": registry["shared_host"],
        "choices": registry["choices"],
        "profiles": registry["profiles"],
    }


def review_profile(registry, name, label):
    string(name, label)
    require(
        name in registry["profiles"] and set(registry["profiles"][name]) == HOST_APPLICATIONS,
        f"{label}: expected a profile with an explicit route for every review host",
    )


def validate_model_policy(policy, label, root=False, host=False, registry=None):
    allowed = {"roles"} if root else {"roles", "personas"}
    table(policy, allowed if host or registry is not None else allowed | {"hosts"}, set(), label)
    if root and registry is not None:
        required = MODEL_ROLES - {"comprehension-reader"}
        require("roles" in policy, f"{label}: missing registry role assignments")
        table(policy["roles"], MODEL_ROLES, required, f"{label}.roles")
    require(bool(policy), f"{label}: expected nonempty policy")
    for group, assignments in policy.items():
        if group == "hosts":
            table(assignments, HOST_APPLICATIONS, set(), f"{label}.hosts")
            require(bool(assignments), f"{label}.hosts: expected nonempty host application overrides")
            for name, override in assignments.items():
                validate_model_policy(override, f"{label}.hosts.{name}", root=root, host=True)
            continue
        names = MODEL_ROLES if group == "roles" else PERSONAS
        table(assignments, names, set(), f"{label}.{group}")
        require(bool(assignments), f"{label}.{group}: expected nonempty assignments")
        for name, fields in assignments.items():
            location = f"{label}.{group}.{name}"
            if registry is not None:
                table(fields, {"profile"}, {"profile"}, location)
                review_profile(registry, fields["profile"], location)
                continue
            table(fields, MODEL_FIELDS, set(), location)
            require(bool(fields), f"{location}: expected model or reasoning_effort")
            for key, value in fields.items():
                string(value, f"{location}.{key}")
                if key == "model":
                    require(
                        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", value) is not None,
                        f"{location}.model: expected explicit model identifier",
                    )
                else:
                    require(value in REASONING_EFFORTS, f"{location}.reasoning_effort: unsupported reasoning string")


def host_application(value, label):
    string(value, label)
    require(value in HOST_APPLICATIONS, f"{label}: expected one of {sorted(HOST_APPLICATIONS)}")


def resolve_models(config, path, repo_id, job, selected_personas, task_policy=None, host=None, complete=True):
    """Return only explicit assignments, preserving the origin of each field.

    With a host application, each policy's `hosts.HOST` override applies directly after that policy.
    """
    roles, persona_assignments = {}, {}
    registry = config.get("model_registry")
    if registry is not None:
        require(task_policy is None, "registry mode rejects invocation model overrides")
        provider = host if host is not None else registry["shared_host"]

    def with_host(policy, source):
        if host is not None and "hosts" in policy and host in policy["hosts"]:
            return [(policy, source), (policy["hosts"][host], f"{source}.hosts.{host}")]
        return [(policy, source)]

    def overlay(target, fields, source):
        if registry is not None:
            if type(fields) is dict:
                source += ".profile"
                profile = fields["profile"]
            else:
                # A repository-specific job override names the profile directly.
                profile = fields
            choice = registry["profiles"][profile][provider]
            target.update(profile=profile, choice=choice, provider=provider)
            target["values"] = {key: registry["choices"][choice][key] for key in MODEL_FIELDS}
            target["sources"] = {key: source for key in MODEL_FIELDS}
            return
        for key, value in fields.items():
            target["values"][key] = value
            target["sources"][key] = f"{source}.{key}"

    def blank():
        return {"values": {}, "sources": {}}

    layers = []
    if "model_policy" in config:
        layers.extend(with_host(config["model_policy"], f"{path}:model_policy"))
    if repo_id is not None and "model_policy" in config["repositories"][repo_id]:
        layers.extend(
            with_host(config["repositories"][repo_id]["model_policy"], f"{path}:repositories.{repo_id}.model_policy")
        )
    # Roles at root/repository level precede repository persona assignments.
    for policy, source in layers:
        if "roles" in policy:
            for role, fields in policy["roles"].items():
                if role not in roles:
                    roles[role] = blank()
                overlay(roles[role], fields, f"{source}.roles.{role}")
    for persona in selected_personas:
        persona_assignments[persona] = copy.deepcopy(roles["reviewer"]) if "reviewer" in roles else blank()
        for policy, source in layers:
            if "personas" in policy and persona in policy["personas"]:
                overlay(persona_assignments[persona], policy["personas"][persona], f"{source}.personas.{persona}")
    task_layers = []
    if job is not None and "model_policy" in job[1]:
        task_layers.extend(with_host(job[1]["model_policy"], f"{path}:jobs.{job[0]}.model_policy"))
    if task_policy is not None:
        validate_model_policy(task_policy, "invocation.model_policy")
        task_layers.extend(with_host(task_policy, "invocation:model_policy"))
    for policy, source in task_layers:
        if "roles" in policy:
            for role, fields in policy["roles"].items():
                if role not in roles:
                    roles[role] = blank()
                overlay(roles[role], fields, f"{source}.roles.{role}")
                if role == "reviewer":
                    for target in persona_assignments.values():
                        overlay(target, fields, f"{source}.roles.{role}")
        if "personas" in policy:
            for persona in selected_personas:
                if persona in policy["personas"]:
                    overlay(persona_assignments[persona], policy["personas"][persona], f"{source}.personas.{persona}")
    if job is not None and "repository_model_profiles" in job[1] and repo_id in job[1]["repository_model_profiles"]:
        for persona, profile in job[1]["repository_model_profiles"][repo_id].items():
            if persona in persona_assignments:
                overlay(
                    persona_assignments[persona],
                    profile,
                    f"{path}:jobs.{job[0]}.repository_model_profiles.{repo_id}.{persona}",
                )
    persona_assignments = {name: value for name, value in persona_assignments.items() if value["values"]}
    for group, assignments in (("roles", roles), ("personas", persona_assignments)) if complete else ():
        for name, assignment in assignments.items():
            require(
                set(assignment["values"]) == MODEL_FIELDS,
                f"model assignment {group}.{name}: requires explicit model and reasoning_effort after inheritance",
            )
    return {"roles": roles, "personas": persona_assignments}


def run_fields(value, label, complete):
    if "personas" in value:
        personas(value["personas"], f"{label}.personas")
    for key in ("scope", "delivery"):
        if key in value:
            string(value[key], f"{label}.{key}")
        elif complete:
            raise ConfigError(f"{label}: missing {key}; provide it explicitly")
    if "delivery" in value:
        require(value["delivery"] in DELIVERIES, f"{label}.delivery: expected one of {sorted(DELIVERIES)}")
    for key in ("max_issues", "max_prs", "max_filed_issues"):
        if key in value:
            require(type(value[key]) is int and value[key] >= 0, f"{label}.{key}: expected nonnegative integer")
    if "final_review" in value:
        require(type(value["final_review"]) is bool, f"{label}.final_review: expected boolean")
    if complete and value["delivery"] != "review":
        require("max_issues" in value, f"{label}: fixing requires explicit max_issues")
    if complete and value["delivery"] == "merge":
        require(
            "final_review" in value and value["final_review"] is True,
            f"{label}: merge requires explicit final_review = true",
        )


def priorities(value, label):
    string(value, label)
    require(Path(value).is_absolute(), f"{label}: expected absolute path")


def outcome_requirements(selected_personas, values, label):
    require(
        OUTCOME_PERSONA not in selected_personas or "outcome_sources" in values,
        f"{label}: {OUTCOME_PERSONA} requires configured outcome_sources",
    )


def priorities_document(values, sources, config, path, job_id, job):
    """Record the configured priorities path.

    Every persona ranks by it, so a configured path must be a nonempty file.
    """
    if job is not None and "priorities" in job:
        values["priorities"], sources["priorities"] = job["priorities"], f"{path}:jobs.{job_id}.priorities"
    elif "priorities" in config:
        values["priorities"], sources["priorities"] = config["priorities"], f"{path}:priorities"
    if "priorities" in values:
        document = Path(values["priorities"])
        require(
            document.is_file() and document.stat().st_size > 0,
            f"priorities: expected existing nonempty file: {document}",
        )


def architecture_policy(job, repo_ids, label):
    policy = job["architecture"]
    keys = {"max_issues", "max_filed_issues", "groups"}
    table(policy, keys, keys, label)
    require(
        job["delivery"] in {"pr", "merge"} and job.get("refresh") == "remote-default",
        f"{label}: requires refreshed PR or merge cycle",
    )
    for key in ("max_issues", "max_filed_issues"):
        require(
            key in job and type(policy[key]) is int and policy[key] >= 0,
            f"{label}: explicit nonnegative {key} required in both lanes",
        )
        require(job[key] or not policy[key], f"{label}: cannot reopen disabled {key}")
    groups = policy["groups"]
    require(type(groups) is dict and groups, f"{label}: missing groups")
    covered = set()
    for name, group in groups.items():
        string(name, label)
        fields = {"repositories", "focus", "complexity"}
        table(group, fields, fields, name)
        string(group["focus"], name)
        strings(group["repositories"], name)
        require(2 <= len(group["repositories"]) <= 4, f"{name}: expected 2–4 related repositories")
        require(type(group["complexity"]) is int and 1 <= group["complexity"] <= 5, f"{name}: complexity must be 1–5")
        covered.update(group["repositories"])
    require(covered == set(repo_ids), f"{label}: groups must cover exactly the job repositories")


def job_repositories(job, label):
    require(
        ("repository" in job) != ("repositories" in job), f"{label}: provide exactly one of repository or repositories"
    )
    if "repository" in job:
        string(job["repository"], f"{label}.repository")
        return [job["repository"]]
    strings(job["repositories"], f"{label}.repositories")
    return job["repositories"]


def read_config(path):
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    table(
        config,
        {
            "schema_version",
            "machine",
            "state_dir",
            "repositories",
            "jobs",
            "model_policy",
            "model_registry",
            "priorities",
        },
        {"schema_version", "repositories"},
        "config",
    )
    require(
        type(config["schema_version"]) is int and config["schema_version"] == 1, "schema_version: expected integer 1"
    )
    if "machine" in config:
        string(config["machine"], "machine")
    if "state_dir" in config:
        string(config["state_dir"], "state_dir")
        require(Path(config["state_dir"]).is_absolute(), "state_dir: expected absolute path")
    if "model_registry" in config:
        config["model_registry"] = read_registry(path, config["model_registry"])
        require("model_policy" in config, "model_registry requires root model_policy")
    registry = config.get("model_registry")
    if "model_policy" in config:
        validate_model_policy(config["model_policy"], "model_policy", root=True, registry=registry)
    if "priorities" in config:
        priorities(config["priorities"], "priorities")
    repos = config["repositories"]
    require(type(repos) is dict and bool(repos), "repositories: expected nonempty table")
    for name, repo in repos.items():
        string(name, "repository ID")
        label = f"repositories.{name}"
        table(
            repo,
            {"path", "remote", "personas", "exclude", "model_policy", "checks", "outcome_sources"},
            {"path", "personas"},
            label,
        )
        if "checks" in repo:
            require(
                type(repo["checks"]) is list and repo["checks"],
                f"{label}.checks: expected explicit nonempty check list",
            )
            try:
                for check in repo["checks"]:
                    checks.validate_declaration(check)
            except ValueError as error:
                raise ConfigError(f"{label}.checks: {error}") from error
            require(
                len({check["id"] for check in repo["checks"]}) == len(repo["checks"]),
                f"{label}.checks: duplicate check id",
            )
        if "model_policy" in repo:
            validate_model_policy(repo["model_policy"], f"{label}.model_policy", registry=registry)
        string(repo["path"], f"{label}.path")
        require(Path(repo["path"]).is_absolute(), f"{label}.path: expected absolute path")
        personas(repo["personas"], f"{label}.personas")
        if "remote" in repo:
            string(repo["remote"], f"{label}.remote")
        if "exclude" in repo:
            strings(repo["exclude"], f"{label}.exclude", nonempty=False)
        if "outcome_sources" in repo:
            validate_outcome_sources(repo["outcome_sources"], f"{label}.outcome_sources")
        require(
            (OUTCOME_PERSONA in repo["personas"]) == ("outcome_sources" in repo),
            f"{label}: {OUTCOME_PERSONA} and outcome_sources must be declared together",
        )
    if "jobs" in config:
        require(type(config["jobs"]) is dict, "jobs: expected table")
        for name, job in config["jobs"].items():
            string(name, "job ID")
            label = f"jobs.{name}"
            table(
                job,
                RUN_KEYS
                | CYCLE_KEYS
                | {
                    "repository",
                    "repositories",
                    "schedule",
                    "model_policy",
                    "priorities",
                    "repository_personas",
                    "repository_model_profiles",
                },
                {"scope", "delivery"},
                label,
            )
            if "priorities" in job:
                priorities(job["priorities"], f"{label}.priorities")
            if "model_policy" in job:
                validate_model_policy(job["model_policy"], f"{label}.model_policy", registry=registry)
            repo_ids = job_repositories(job, label)
            for repo_id in repo_ids:
                require(repo_id in repos, f"{label}: unknown repository {repo_id}")
                require("remote" in repos[repo_id], f"{label}: named jobs require repository remote: {repo_id}")
            if "repository_personas" in job:
                overrides = job["repository_personas"]
                table(overrides, set(repo_ids), set(), f"{label}.repository_personas")
                require(bool(overrides), f"{label}.repository_personas: expected nonempty overrides")
                for repo_id, selected in overrides.items():
                    personas(selected, f"{label}.repository_personas.{repo_id}")
                    outcome_requirements(selected, repos[repo_id], f"{label}: repository {repo_id}")
            require("machine" in config, f"{label}: named jobs require machine binding")
            run_fields(job, label, complete=True)
            if "repository_model_profiles" in job:
                section = f"{label}.repository_model_profiles"
                overrides = job["repository_model_profiles"]
                require(
                    registry is not None and overrides, f"{section}: requires model_registry and explicit overrides"
                )
                table(overrides, set(repo_ids), set(), section)
                for repo_id, assignments in overrides.items():
                    selected = repos[repo_id]["personas"]
                    if "personas" in job:
                        selected = job["personas"]
                    if "repository_personas" in job and repo_id in job["repository_personas"]:
                        selected = job["repository_personas"][repo_id]
                    table(assignments, set(selected), set(), f"{section}.{repo_id}")
                    require(bool(assignments), f"{section}.{repo_id}: expected persona overrides")
                    for persona, profile in assignments.items():
                        review_profile(registry, profile, f"{section}.{repo_id}.{persona}")
            if "architecture" in job:
                architecture_policy(job, repo_ids, f"{label}.architecture")
            if "personas" in job:
                for repo_id in repo_ids:
                    outcome_requirements(job["personas"], repos[repo_id], f"{label}: repository {repo_id}")
            if "selection" in job:
                require(
                    job["selection"] in ("all", "changed-or-pending"),
                    f"{label}.selection: expected all or changed-or-pending",
                )
            if "refresh" in job:
                require(job["refresh"] == "remote-default", f"{label}.refresh: expected remote-default")
            if "schedule" in job:
                schedule = job["schedule"]
                table(schedule, {"enabled", "cadence", "timezone"}, {"enabled"}, f"{label}.schedule")
                require(type(schedule["enabled"]) is bool, f"{label}.schedule.enabled: expected boolean")
                for key in ("cadence", "timezone"):
                    if key in schedule:
                        string(schedule[key], f"{label}.schedule.{key}")
                if "timezone" in schedule:
                    try:
                        ZoneInfo(schedule["timezone"])
                    except (ZoneInfoNotFoundError, ValueError):
                        raise ConfigError(f"{label}.schedule.timezone: unknown timezone") from None
    return config


def git(path, *args):
    result = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    require(result.returncode == 0, f"checkout verification failed: git {' '.join(args)} at {path}")
    return result.stdout.strip()


def verify_checkout(values):
    if "machine" in values:
        require(values["machine"] == platform.node(), "machine: configured identity does not match this host")
    path = Path(values["path"])
    require(path.is_absolute() and path.is_dir(), "path: expected existing absolute checkout directory")
    root = Path(git(path, "rev-parse", "--show-toplevel")).resolve()
    require(root == path.resolve(), f"path: must name checkout root, found {root}")
    verified = {"checkout": str(root), "machine": platform.node()}
    if "remote" in values:
        actual = git(path, "remote", "get-url", "--all", "origin").splitlines()
        require(actual == [values["remote"]], "remote: origin must have exactly the configured URL")
        verified["origin"] = actual[0]
    verified["head"] = git(path, "rev-parse", "--verify", "HEAD")
    return verified


def resolve_cycle(config_path, job_id, model_policy=None, host_application=None):
    """Resolve an explicit lifecycle job without fetching, creating state, or executing work."""
    path = Path(config_path).expanduser().resolve()
    return _resolve_cycle(read_config(path), path, job_id, model_policy, host=host_application)


def _resolve_cycle(config, path, job_id, model_policy=None, selected_personas=None, host=None):
    if host is not None:
        host_application(host, "host application")
    require("jobs" in config and job_id in config["jobs"], f"unknown job: {job_id}")
    job = config["jobs"][job_id]
    for key in ("machine", "state_dir"):
        require(key in config, f"cycle: missing explicit {key}")
    for key in ("selection", "refresh"):
        require(key in job, f"cycle: missing explicit {key}")
    repo_ids = job_repositories(job, f"jobs.{job_id}")
    values = {key: config[key] for key in ("machine", "state_dir")}
    sources = {key: f"{path}:{key}" for key in values}
    for key in (RUN_KEYS - {"personas"}) | CYCLE_KEYS | {"schedule"}:
        if key in job:
            values[key] = job[key]
            sources[key] = f"{path}:jobs.{job_id}.{key}"
    repositories = []
    for repo_id in repo_ids:
        repo_values = dict(config["repositories"][repo_id])
        repo_sources = {key: f"{path}:repositories.{repo_id}.{key}" for key in repo_values}
        if "personas" in job:
            repo_values["personas"] = job["personas"]
            repo_sources["personas"] = f"{path}:jobs.{job_id}.personas"
        if "repository_personas" in job and repo_id in job["repository_personas"]:
            repo_values["personas"] = job["repository_personas"][repo_id]
            repo_sources["personas"] = f"{path}:jobs.{job_id}.repository_personas.{repo_id}"
        if selected_personas is not None:
            personas(selected_personas, "run.personas")
            repo_values["personas"] = selected_personas
            repo_sources["personas"] = "invocation:--persona"
        outcome_requirements(repo_values["personas"], repo_values, f"repository {repo_id}")
        assignments = resolve_models(config, path, repo_id, (job_id, job), repo_values["personas"], model_policy, host)
        verification = verify_checkout({**repo_values, "machine": values["machine"]})
        push_urls = git(repo_values["path"], "remote", "get-url", "--push", "--all", "origin").splitlines()
        require(push_urls == [repo_values["remote"]], f"remote: origin push URL must equal configured URL: {repo_id}")
        verification["push_origin"] = push_urls[0]
        repositories.append(
            {
                "id": repo_id,
                "values": repo_values,
                "sources": repo_sources,
                "verification": verification,
                "model_assignments": assignments,
            }
        )
        if host is not None:
            # What the assignments are without any host override: the same for every host application,
            # so a cycle can compare repositories across runs started by different ones.
            repositories[-1]["model_assignments_shared"] = resolve_models(
                config, path, repo_id, (job_id, job), repo_values["personas"], model_policy, complete=False
            )
    outcome = any(OUTCOME_PERSONA in repo["values"]["personas"] for repo in repositories)
    priorities_document(values, sources, config, path, job_id, job)
    optional = {"max_issues", "max_prs", "max_filed_issues", "final_review", "schedule"} | (
        {"priorities"} if outcome else set()
    )
    result = {
        "status": "resolved",
        "execution": "preview_only",
        "selection": {"config": str(path), "job": job_id, "repositories": repo_ids},
        "values": values,
        "sources": sources,
        "repositories": repositories,
        "unspecified": sorted(optional - set(values)),
    }
    return configured_result(result, config, host)


def configured_result(result, config, host):
    if host is not None:
        result["host_application"] = host
    if "model_registry" in config:
        registry = config["model_registry"]
        result["model_registry"] = {
            "path": registry["path"],
            "sha256": registry["sha256"],
            "shared_host": registry["shared_host"],
            "provider": host if host is not None else registry["shared_host"],
            "evidence": "configured",
        }
    return result


def resolve(args):
    values, sources = {}, {}
    config, config_path, repo_id, job = {}, None, None, None
    task_policy = None
    if args.model_policy is not None:
        task_policy = json.loads(args.model_policy)
        validate_model_policy(task_policy, "invocation.model_policy")

    def add(key, value, source):
        values[key] = value
        sources[key] = source

    if args.config is not None:
        require(args.path is None, "--path cannot be combined with --config; select a named repository")
        require((args.job is None) != (args.repo is None), "--config requires exactly one of --job or --repo")
        config_path = Path(args.config).expanduser().resolve()
        config = read_config(config_path)
        if "machine" in config:
            add("machine", config["machine"], f"{config_path}:machine")
        if args.job is not None:
            require("jobs" in config and args.job in config["jobs"], f"unknown job: {args.job}")
            job = config["jobs"][args.job]
            if "repositories" in job:
                require(
                    args.machine is None and args.remote is None,
                    "--machine and --remote cannot override configured identity",
                )
                result = _resolve_cycle(
                    config, config_path, args.job, task_policy, args.personas, args.host_application
                )
                for key in RUN_KEYS:
                    value = getattr(args, key)
                    if value is None:
                        continue
                    flag = "persona" if key == "personas" else key.replace("_", "-")
                    targets = result["repositories"] if key == "personas" else [result]
                    for target in targets:
                        target["values"][key] = value
                        target["sources"][key] = f"invocation:--{flag}"
                run_fields(result["values"], "run", complete=True)
                for repo in result["repositories"]:
                    personas(repo["values"]["personas"], "run.personas")
                    outcome_requirements(repo["values"]["personas"], repo["values"], f"repository {repo['id']}")
                result["unspecified"] = sorted(set(result["unspecified"]) - set(result["values"]))
                return result
            repo_id = job["repository"]
        else:
            job = None
            repo_id = args.repo
        require(repo_id in config["repositories"], f"unknown repository: {repo_id}")
        for key, value in config["repositories"][repo_id].items():
            add(key, value, f"{config_path}:repositories.{repo_id}.{key}")
        if job is not None:
            for key, value in job.items():
                if key not in {"repository", "repository_personas", "repository_model_profiles"}:
                    add(key, value, f"{config_path}:jobs.{args.job}.{key}")
        if job is not None and "repository_personas" in job and repo_id in job["repository_personas"]:
            add(
                "personas",
                job["repository_personas"][repo_id],
                f"{config_path}:jobs.{args.job}.repository_personas.{repo_id}",
            )
        selection = {"config": str(config_path), "repository": repo_id, "job": args.job}
    else:
        require(args.repo is None and args.job is None, "--repo and --job require --config")
        require(args.path is not None, "direct run requires --path")
        add("path", args.path, "invocation:--path")
        selection = {"config": None, "repository": None, "job": None}
    for key in RUN_KEYS | {"remote", "machine"}:
        value = getattr(args, key)
        if value is not None:
            require(
                args.config is None or key not in {"remote", "machine"}, f"--{key} cannot override configured identity"
            )
            flag = "persona" if key == "personas" else key.replace("_", "-")
            add(key, value, f"invocation:--{flag}")
    require("personas" in values, "personas: select at least one persona explicitly")
    run_fields(values, "run", complete=True)
    outcome_requirements(values["personas"], values, "run")
    if args.host_application is not None:
        host_application(args.host_application, "--host-application")
    if args.config is not None:
        priorities_document(values, sources, config, config_path, args.job, job)
    for key in ("path", "machine", "remote"):
        if key in values:
            string(values[key], key)
    assignments = resolve_models(
        config,
        config_path,
        repo_id,
        (args.job, job) if job is not None else None,
        values["personas"],
        task_policy,
        args.host_application,
    )
    verification = verify_checkout(values)
    result = {
        "status": "resolved",
        "execution": "preview_only",
        "selection": selection,
        "values": values,
        "sources": sources,
        "unspecified": sorted((RUN_KEYS | {"exclude", "remote", "machine", "schedule"}) - set(values)),
        "verification": verification,
        "model_assignments": assignments,
    }
    return configured_result(result, config, args.host_application)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", allow_abbrev=False, help="validate schema only; no checkout checks")
    validate.add_argument("--config", required=True)
    preview = sub.add_parser("resolve", allow_abbrev=False, help="preview settings and verify selected local checkout")
    for name in ("config", "job", "repo", "path", "scope", "delivery", "remote", "machine"):
        preview.add_argument(f"--{name}")
    preview.add_argument("--model-policy", help="explicit task model policy as JSON")
    preview.add_argument("--host-application", help="host application whose model_policy hosts overrides apply")
    preview.add_argument("--persona", dest="personas", action="append")
    preview.add_argument("--max-issues", type=int)
    preview.add_argument("--max-prs", type=int)
    preview.add_argument("--max-filed-issues", type=int)
    preview.add_argument("--final-review", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    try:
        if args.command == "validate":
            path = Path(args.config).expanduser().resolve()
            config = read_config(path)
            output = {
                "status": "valid_schema",
                "config": str(path),
                "checkout_verified": False,
                "repositories": sorted(config["repositories"]),
                "jobs": sorted(config["jobs"]) if "jobs" in config else [],
            }
        else:
            output = resolve(args)
        print(json.dumps(output, indent=2, sort_keys=True))
        return 0
    except (ConfigError, OSError, tomllib.TOMLDecodeError, json.JSONDecodeError) as error:
        print(f"review-run: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
