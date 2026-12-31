# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest==9.2.0"]
# ///
"""Run in the isolated audit directory described in MEASUREMENTS.md."""

from comparison import compare


def test_extra_setup_is_a_loss_even_when_the_suite_gets_shorter():
    result = compare(
        {
            "before": {"testLines": 12, "fixtureLines": 0, "work": {"launch": 2, "write": 5}},
            "after": {"testLines": 9, "fixtureLines": 4, "work": {"launch": 3, "write": 0}},
            "weights": {"launch": 10, "write": 1},
            "pairedNs": [[100, 80], [200, 140], [500, 400]],
        }
    )["changes"]
    assert result["testLines"]["percent"] == 25
    assert result["fixtureLines"]["percent"] is None
    assert result["weightedWork"]["percent"] == -20
    work = result["weightedWork"]
    assert (work["before"], work["after"], work["saved"]) == (25, 30, -5)
    assert result["runtime"]["medianPercent"] == 20
