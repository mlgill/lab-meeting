# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Count the words of instruction files an agent reads in a checkout. Measures; never judges."""

import argparse
import json
import os
import sys
from fnmatch import fnmatch
from pathlib import Path

NAMES = {"SKILL.md", "AGENTS.md", "CLAUDE.md"}
SKIPPED = {"node_modules", ".git", "vendor", "vendored", "third_party", "fixtures", "__fixtures__", "testdata"}


def instruction(relative, includes):
    path = Path(relative)
    if (
        path.name in NAMES
        or path.name.endswith("job-brief.md")
        or fnmatch(path.name, "*scheduled-prompt*.txt")
        or (path.suffix == ".md" and "references" in path.parts[:-1])
    ):
        return True
    # fnmatch's * also crosses '/'; a leading **/ also matches at the top level.
    return any(fnmatch(relative, glob) or (glob.startswith("**/") and fnmatch(relative, glob[3:])) for glob in includes)


def measure(checkout, includes=()):
    files = {}
    for directory, subdirectories, names in os.walk(checkout):
        subdirectories[:] = sorted(name for name in subdirectories if name not in SKIPPED)
        for name in names:
            relative = (Path(directory) / name).relative_to(checkout).as_posix()
            if instruction(relative, includes):
                files[relative] = len((checkout / relative).read_text(errors="replace").split())
    files = dict(sorted(files.items()))
    largest = sorted(files.items(), key=lambda item: (-item[1], item[0]))[:10]
    return {
        "checkout": str(checkout),
        "files": files,
        "total": sum(files.values()),
        "largest": [{"path": path, "words": words} for path, words in largest],
    }


def compare(current, previous):
    old, new = previous["files"], current["files"]
    changes = {path: new.get(path, 0) - old.get(path, 0) for path in sorted(set(old) | set(new))}
    return {
        "previous_total": previous["total"],
        "total": current["total"] - previous["total"],
        "files": {path: change for path, change in changes.items() if change},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="repository checkout to measure")
    parser.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="GLOB",
        help="extra path glob relative to the checkout; repeatable",
    )
    parser.add_argument(
        "--previous", type=Path, metavar="FILE", help="an earlier output of this script to compare with"
    )
    parser.add_argument("--write", type=Path, metavar="FILE", help="also save the output here")
    args = parser.parse_args(argv)
    checkout = args.checkout.expanduser().resolve()
    if not checkout.is_dir():
        parser.error(f"not a readable directory: {args.checkout}")
    result = measure(checkout, args.include)
    if args.previous is not None:
        result["change"] = compare(result, json.loads(args.previous.read_text()))
    text = json.dumps(result, indent=2) + "\n"
    if args.write is not None:
        args.write.write_text(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
