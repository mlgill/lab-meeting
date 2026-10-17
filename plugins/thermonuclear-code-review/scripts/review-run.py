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


def read_config(path):
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    table(config, {"schema_version", "machine", "repositories", "jobs"},
          {"schema_version", "repositories"}, "config")
    require(type(config["schema_version"]) is int and config["schema_version"] == 1,
            "schema_version: expected integer 1")
    if "machine" in config:
        string(config["machine"], "machine")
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
            table(job, RUN_KEYS | {"repository", "schedule"}, {"repository", "scope", "delivery"}, label)
            string(job["repository"], f"{label}.repository")
            require(job["repository"] in repos, f"{label}: unknown repository {job['repository']}")
            require("machine" in config, f"{label}: named jobs require machine binding")
            require("remote" in repos[job["repository"]], f"{label}: named jobs require repository remote")
            run_fields(job, label, complete=True)
            if "schedule" in job:
                schedule = job["schedule"]
                table(schedule, {"enabled", "cadence", "timezone"}, {"enabled"}, f"{label}.schedule")
                require(type(schedule["enabled"]) is bool and schedule["enabled"] is False,
                        f"{label}.schedule.enabled: only false is supported; scheduling is not implemented")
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
