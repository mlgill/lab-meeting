# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Describe independent offline measurements. Eligibility stays with the contract gates."""

import argparse
import json
from pathlib import Path
from statistics import median


def reduction(before, after):
    """Positive means less work relative to the original baseline."""
    saved = before - after
    return dict(before=before, after=after, saved=saved, percent=100 * saved / before if before else None)


def compare(data):
    """Use nonnegative counts. Apply the same declared weights to both snapshots."""
    before, after, weights = (data[k] for k in ("before", "after", "weights"))
    measures = {"testLines", "fixtureLines", "nonblank", "decisions", "duplicateExtraStatements"}
    if not before or before.keys() != after.keys() or before.keys() - measures - {"work"}:
        raise ValueError("Use identical supported measurements")
    result = {}
    for name in before:
        if name == "work":
            continue
        if any(type(n) is not int or n < 0 for n in (before[name], after[name])):
            raise ValueError("Expected nonnegative counts")
        result[name] = reduction(before[name], after[name])
    if "work" in before:
        if not weights or any(not k.strip() or type(v) is not int or v <= 0 for k, v in weights.items()):
            raise ValueError("Declare positive integer weights per work unit")
        totals = []
        for row in (before, after):
            work = row["work"]
            if work.keys() != weights.keys() or any(type(n) is not int or n < 0 for n in work.values()):
                raise ValueError("Work counts must match the frozen units")
            totals.append(sum(work[k] * weights[k] for k in weights))
        result["weightedWork"] = reduction(*totals)
    elif weights:
        raise ValueError("Weights without work counts")
    if "pairedNs" in data:
        pairs = data["pairedNs"]
        if not pairs or any(
            not isinstance(p, list) or len(p) != 2 or any(type(n) is not int or n <= 0 for n in p) for p in pairs
        ):
            raise ValueError("Expected positive [before, after] nanosecond pairs")
        result["runtime"] = dict(
            medianSavedNs=median(a - b for a, b in pairs),
            medianPercent=median(reduction(a, b)["percent"] for a, b in pairs),
        )
    return {"raw": data, "changes": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(json.loads(args.evidence.read_text())), indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
