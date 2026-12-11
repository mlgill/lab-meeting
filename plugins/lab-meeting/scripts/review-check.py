# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Execute one explicitly authorized repository setup/check; no timeouts or installs inferred."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_declaration(check):
    require(
        type(check) is dict and set(check) == {"id", "cwd", "setup", "test", "identity_files", "authorization"},
        "check requires explicit id/cwd/setup/test/identity_files/authorization",
    )
    require(type(check["id"]) is str and check["id"].strip(), "check id required")
    for key in ("cwd",):
        relative(check[key])
    for key in ("setup", "test"):
        require(
            type(check[key]) is list and check[key] and all(type(arg) is str and arg for arg in check[key]),
            "check commands require nonempty argv arrays",
        )
    files = check["identity_files"]
    require(
        type(files) is list and files and all(type(file) is str for file in files) and len(set(files)) == len(files),
        "explicit unique manifest/lock/setup identity files required",
    )
    for file in files:
        relative(file)
    authority = check["authorization"]
    require(
        type(authority) is dict
        and set(authority) == {"disposition", "reason", "evidence"}
        and type(authority["disposition"]) is str
        and authority["disposition"] in {"authorized", "forbidden"}
        and type(authority["reason"]) is str
        and authority["reason"].strip()
        and type(authority["evidence"]) is str
        and Path(authority["evidence"]).is_absolute(),
        "check requires explicit authorization/prohibition and absolute evidence file",
    )
    return check


def relative(value):
    require(
        type(value) is str and value and not Path(value).is_absolute() and ".." not in Path(value).parts,
        "check paths must stay within the task checkout",
    )


def inside(root, value):
    relative(value)
    path = root / value
    require(path.resolve(strict=True).is_relative_to(root), "check path escapes task checkout")
    return path


def git(root, *args):
    process = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    require(process.returncode == 0, "cannot inspect declared checkout Git identity/files")
    return process.stdout


def snapshot(worktree, check):
    root = Path(worktree).resolve(strict=True)
    require(
        Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip()).resolve() == root,
        "check requires the isolated checkout root",
    )
    cwd = inside(root, check["cwd"])
    require(cwd.is_dir(), "check cwd must be a directory")
    files = {}
    for name in check["identity_files"]:
        path = inside(root, name)
        require(path.is_file() and not path.is_symlink(), "check identity requires regular manifest/lock/setup files")
        git(root, "ls-files", "--error-unmatch", "--", name)
        files[name] = sha(path)
    authority = Path(check["authorization"]["evidence"]).resolve(strict=True)
    require(authority.is_file() and authority.stat().st_size > 0, "authorization evidence must be a nonempty file")
    stat = root.stat()
    return {
        "worktree": str(root),
        "device": stat.st_dev,
        "inode": stat.st_ino,
        "head": os.fsdecode(git(root, "rev-parse", "HEAD")).strip(),
        "tracked_diff_sha256": hashlib.sha256(git(root, "diff", "--binary", "HEAD", "--")).hexdigest(),
        "identity_files": files,
        "authorization": {"path": str(authority), "sha256": sha(authority)},
    }


def command(argv, cwd, log):
    with log.open("xb") as output:
        os.chmod(log, 0o600)
        try:
            process = subprocess.run(argv, cwd=cwd, stdout=output, stderr=subprocess.STDOUT)
            code = process.returncode
        except OSError as error:
            output.write((str(error) + "\n").encode())
            code = None
    return {"argv": argv, "exit_code": code, "log": {"path": log.name, "sha256": sha(log)}}


def run(worktree, check, evidence_directory):
    validate_declaration(check)
    before = snapshot(worktree, check)
    parent = Path(evidence_directory).resolve(strict=True)
    directory = Path(tempfile.mkdtemp(prefix="check-", dir=parent))
    result = {
        "schema_version": 1,
        "check": check,
        "snapshot": before,
        "setup": {"state": "not-attempted"},
        "test": {"state": "not-run"},
    }
    if check["authorization"]["disposition"] == "forbidden":
        result["state"] = "forbidden"
    else:
        cwd = Path(before["worktree"]) / check["cwd"]
        setup = command(check["setup"], cwd, directory / "setup.log")
        result["setup"] = {**setup, "state": "succeeded" if setup["exit_code"] == 0 else "failed"}
        if setup["exit_code"] != 0:
            result["state"] = "setup-failed"
        elif snapshot(worktree, check) != before:
            result["state"] = "source-changed"
        else:
            test = command(check["test"], cwd, directory / "test.log")
            result["test"] = {**test, "state": "passed" if test["exit_code"] == 0 else "failed"}
            result["state"] = "passed" if test["exit_code"] == 0 else "test-failed"
    result["after"] = snapshot(worktree, check)
    if result["after"] != before:
        result["state"] = "source-changed"
    path = directory / "result.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    os.chmod(path, 0o600)
    return path


def validate(path, worktree, check):
    validate_declaration(check)
    path = Path(path)
    result = json.loads(path.read_text())
    require(result["schema_version"] == 1 and result["check"] == check, "check result declaration changed")
    require(
        result["snapshot"] == result["after"] == snapshot(worktree, check),
        "check result is stale for this source/lock/checkout/authority",
    )
    for phase in ("setup", "test"):
        if "log" in result[phase]:
            atom = result[phase]["log"]
            require(
                atom["path"] == phase + ".log" and sha(path.parent / atom["path"]) == atom["sha256"],
                "check execution log changed",
            )
    state = result["state"]
    require(
        state in {"passed", "setup-failed", "test-failed", "forbidden"}, "check execution incomplete or source changed"
    )
    if state == "forbidden":
        require(
            check["authorization"]["disposition"] == "forbidden"
            and result["setup"] == {"state": "not-attempted"}
            and result["test"] == {"state": "not-run"},
            "forbidden setup was attempted",
        )
    else:
        require(
            check["authorization"]["disposition"] == "authorized"
            and "log" in result["setup"]
            and result["setup"]["argv"] == check["setup"],
            "missing actual setup evidence",
        )
        setup_ok = result["setup"]["exit_code"] == 0
        require(result["setup"]["state"] == ("succeeded" if setup_ok else "failed"), "setup outcome mismatch")
        if state == "setup-failed":
            require(
                not setup_ok and result["test"] == {"state": "not-run"},
                "setup failure cannot claim an application result",
            )
        else:
            require(
                setup_ok
                and "log" in result["test"]
                and result["test"]["argv"] == check["test"]
                and result["test"]["state"] == ("passed" if state == "passed" else "failed")
                and (result["test"]["exit_code"] == 0) == (state == "passed"),
                "test outcome mismatch",
            )
    return result


def summary(result):
    return {
        "id": result["check"]["id"],
        "state": result["state"],
        "setup": result["setup"]["state"],
        "test": result["test"]["state"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--check", required=True, help="explicit reviewed check JSON")
    parser.add_argument("--evidence-directory", required=True)
    args = parser.parse_args()
    try:
        path = run(args.worktree, json.loads(Path(args.check).read_text()), args.evidence_directory)
        print(json.dumps({"result": str(path), **summary(json.loads(path.read_text()))}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(json.dumps({"status": "error", "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
