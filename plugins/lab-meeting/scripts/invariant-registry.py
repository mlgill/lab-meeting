# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Store reviewer-derived invariant evidence outside a repository, locally only."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--repository-id", required=True, help="Stable repository key from explicit host configuration")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    repo = Path(
        subprocess.check_output(["git", "-C", str(args.repo), "rev-parse", "--show-toplevel"], text=True).strip()
    ).resolve()
    state = args.state_dir.resolve()
    if state == repo or repo in state.parents:
        parser.error("state directory must be outside the repository")
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    evidence = json.loads(args.evidence.read_text())
    required = {"id", "rule", "source_revision", "evidence", "scope", "exceptions", "supersedes", "status"}
    if not isinstance(evidence, list):
        parser.error("evidence must be an array of invariant records")
    ids = set()
    for item in evidence:
        if not isinstance(item, dict) or set(item) != required:
            parser.error("each invariant must supply exactly " + ", ".join(sorted(required)))
        if any(
            not isinstance(item[key], str) or not item[key].strip()
            for key in ("id", "rule", "source_revision", "scope")
        ):
            parser.error("identity, rule, scope and revision must be nonempty strings")
        if (
            any(not isinstance(item[key], list) for key in ("evidence", "exceptions", "supersedes"))
            or not item["evidence"]
        ):
            parser.error("evidence must be nonempty; exceptions and supersedes must be explicit lists")
        if item["status"] not in ("current", "superseded", "uncertain") or item["id"] in ids:
            parser.error("invalid status or duplicate invariant id")
        subprocess.run(["git", "-C", str(repo), "cat-file", "-e", item["source_revision"] + "^{commit}"], check=True)
        ids.add(item["id"])
    if not args.repository_id.strip():
        parser.error("repository id must be nonempty")
    key = hashlib.sha256(args.repository_id.encode()).hexdigest()[:24]
    directory = state / "invariants" / key
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    target = directory / (revision + ".json")
    payload = {
        "schema_version": 1,
        "repository_id": args.repository_id,
        "verified_revision": revision,
        "invariants": evidence,
    }
    # Exclusive creation preserves earlier evidence instead of silently overwriting it.
    with target.open("x", encoding="utf-8") as stream:
        os.chmod(target, 0o600)
        json.dump(payload, stream, indent=2)
        stream.write("\n")
    print(target)


if __name__ == "__main__":
    main()
