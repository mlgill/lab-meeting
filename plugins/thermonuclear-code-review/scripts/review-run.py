# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Validate one explicit review configuration and preview a local run; never execute it."""

import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys
import tomllib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


PERSONAS = {
    "thermonuclear-code-review", "research-code-review",
    "scientific-validity-review", "testing-integration-review",
}
DELIVERIES = {"review", "fix", "commit", "pr", "merge"}
RUN_KEYS = {"personas", "scope", "delivery", "max_issues", "max_prs", "final_review"}
CYCLE_KEYS = {"selection", "refresh"}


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
    for key in ("max_issues", "max_prs"):
        if key in value:
            require(type(value[key]) is int and value[key] >= 0, f"{label}.{key}: expected nonnegative integer")
    if "final_review" in value:
        require(type(value["final_review"]) is bool, f"{label}.final_review: expected boolean")
    if complete and value["delivery"] != "review":
        require("max_issues" in value, f"{label}: fixing requires explicit max_issues")
    if complete and value["delivery"] == "merge":
        require("final_review" in value and value["final_review"] is True,
                f"{label}: merge requires explicit final_review = true")


def job_repositories(job, label):
    require(("repository" in job) != ("repositories" in job),
            f"{label}: provide exactly one of repository or repositories")
    if "repository" in job:
        string(job["repository"], f"{label}.repository")
        return [job["repository"]]
    strings(job["repositories"], f"{label}.repositories")
    return job["repositories"]


def read_config(path):
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    table(config, {"schema_version", "machine", "state_dir", "repositories", "jobs"},
          {"schema_version", "repositories"}, "config")
    require(type(config["schema_version"]) is int and config["schema_version"] == 1,
            "schema_version: expected integer 1")
    if "machine" in config:
        string(config["machine"], "machine")
    if "state_dir" in config:
        string(config["state_dir"], "state_dir")
        require(Path(config["state_dir"]).is_absolute(), "state_dir: expected absolute path")
    repos = config["repositories"]
    require(type(repos) is dict and bool(repos), "repositories: expected nonempty table")
    for name, repo in repos.items():
        string(name, "repository ID")
        label = f"repositories.{name}"
        table(repo, {"path", "remote", "personas", "exclude"}, {"path", "personas"}, label)
        string(repo["path"], f"{label}.path")
        require(Path(repo["path"]).is_absolute(), f"{label}.path: expected absolute path")
        personas(repo["personas"], f"{label}.personas")
        if "remote" in repo:
            string(repo["remote"], f"{label}.remote")
        if "exclude" in repo:
            strings(repo["exclude"], f"{label}.exclude", nonempty=False)
    if "jobs" in config:
        require(type(config["jobs"]) is dict, "jobs: expected table")
        for name, job in config["jobs"].items():
            string(name, "job ID")
            label = f"jobs.{name}"
            table(job, RUN_KEYS | CYCLE_KEYS | {"repository", "repositories", "schedule"},
                  {"scope", "delivery"}, label)
            repo_ids = job_repositories(job, label)
            for repo_id in repo_ids:
                require(repo_id in repos, f"{label}: unknown repository {repo_id}")
                require("remote" in repos[repo_id], f"{label}: named jobs require repository remote: {repo_id}")
            require("machine" in config, f"{label}: named jobs require machine binding")
            run_fields(job, label, complete=True)
            if "selection" in job:
                require(job["selection"] in ("all", "changed-or-pending"),
                        f"{label}.selection: expected all or changed-or-pending")
            if "refresh" in job:
                require(job["refresh"] == "remote-default", f"{label}.refresh: expected remote-default")
            if "schedule" in job:
                schedule = job["schedule"]
                table(schedule, {"enabled", "cadence", "timezone"}, {"enabled"}, f"{label}.schedule")
                require(type(schedule["enabled"]) is bool,
                        f"{label}.schedule.enabled: expected boolean")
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


def resolve_cycle(config_path, job_id):
    """Resolve an explicit lifecycle job without fetching, creating state, or executing work."""
    path = Path(config_path).expanduser().resolve()
    return _resolve_cycle(read_config(path), path, job_id)


def _resolve_cycle(config, path, job_id):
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
        verification = verify_checkout({**repo_values, "machine": values["machine"]})
        push_urls = git(repo_values["path"], "remote", "get-url", "--push", "--all", "origin").splitlines()
        require(push_urls == [repo_values["remote"]],
                f"remote: origin push URL must equal configured URL: {repo_id}")
        verification["push_origin"] = push_urls[0]
        repositories.append({"id": repo_id, "values": repo_values,
                             "sources": repo_sources, "verification": verification})
    return {"status": "resolved", "execution": "preview_only",
            "selection": {"config": str(path), "job": job_id, "repositories": repo_ids},
            "values": values, "sources": sources, "repositories": repositories,
            "unspecified": sorted({"max_issues", "max_prs", "final_review", "schedule"} - set(values))}


def resolve(args):
    values, sources = {}, {}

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
                require(args.machine is None and args.remote is None,
                        "--machine and --remote cannot override configured identity")
                result = _resolve_cycle(config, config_path, args.job)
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
                if key != "repository":
                    add(key, value, f"{config_path}:jobs.{args.job}.{key}")
        selection = {"config": str(config_path), "repository": repo_id, "job": args.job}
    else:
        require(args.repo is None and args.job is None, "--repo and --job require --config")
        require(args.path is not None, "direct run requires --path")
        add("path", args.path, "invocation:--path")
        selection = {"config": None, "repository": None, "job": None}
    for key in RUN_KEYS | {"remote", "machine"}:
        value = getattr(args, key)
        if value is not None:
            require(args.config is None or key not in {"remote", "machine"},
                    f"--{key} cannot override configured identity")
            flag = "persona" if key == "personas" else key.replace("_", "-")
            add(key, value, f"invocation:--{flag}")
    require("personas" in values, "personas: select at least one persona explicitly")
    run_fields(values, "run", complete=True)
    for key in ("path", "machine", "remote"):
        if key in values:
            string(values[key], key)
    verification = verify_checkout(values)
    return {"status": "resolved", "execution": "preview_only", "selection": selection,
            "values": values, "sources": sources,
            "unspecified": sorted((RUN_KEYS | {"exclude", "remote", "machine", "schedule"}) - set(values)),
            "verification": verification}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", allow_abbrev=False, help="validate schema only; no checkout checks")
    validate.add_argument("--config", required=True)
    preview = sub.add_parser("resolve", allow_abbrev=False, help="preview settings and verify selected local checkout")
    for name in ("config", "job", "repo", "path", "scope", "delivery", "remote", "machine"):
        preview.add_argument(f"--{name}")
    preview.add_argument("--persona", dest="personas", action="append")
    preview.add_argument("--max-issues", type=int)
    preview.add_argument("--max-prs", type=int)
    preview.add_argument("--final-review", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    try:
        if args.command == "validate":
            path = Path(args.config).expanduser().resolve()
            config = read_config(path)
            output = {"status": "valid_schema", "config": str(path), "checkout_verified": False,
                      "repositories": sorted(config["repositories"]),
                      "jobs": sorted(config["jobs"]) if "jobs" in config else []}
        else:
            output = resolve(args)
        print(json.dumps(output, indent=2, sort_keys=True))
        return 0
    except (ConfigError, OSError, tomllib.TOMLDecodeError) as error:
        print(f"review-run: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
