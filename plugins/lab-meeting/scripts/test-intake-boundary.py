# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Consumer-owned handoffs into the real resolver, provider adapter and review-cycle launcher.

Only outbound Git transport and GitHub responses are replaced. Local Git,
configuration resolution, provider parsing, pinning and durable closeout are real.
No operational workflow, credentials, installs or live provider calls are used.
"""

import argparse
import importlib.util
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


def load(path):
    spec = importlib.util.spec_from_file_location("boundary_cycle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(packet, plugin):
    assert packet["interface_version"] == 1, "unsupported intake test interface"
    assert packet["handoffs"], "at least one real consumer handoff required"
    plugin = Path(plugin).resolve()
    assert (plugin / "scripts/review-cycle.py").is_file(), "explicit review plugin root required"
    cycle_module = load(plugin / "scripts/review-cycle.py")
    results = []
    for handoff in packet["handoffs"]:
        assert set(handoff) == {"entrypoint", "job", "repository", "remote", "policy"}
        assert handoff["job"] in handoff["policy"], "job absent from actual instructions"
        assert handoff["entrypoint"] and handoff["repository"]
        with tempfile.TemporaryDirectory(prefix="review-boundary-") as directory:
            root = Path(directory).resolve()
            repo = root / "source"
            repo.mkdir()

            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", str(repo), *args], text=True, stderr=subprocess.DEVNULL
                ).strip()

            git("init", "-b", "main")
            git(
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "--allow-empty",
                "-m",
                "Fixture",
            )
            git("remote", "add", "origin", handoff["remote"])
            head = git("rev-parse", "HEAD")
            config = root / "review.toml"
            alias, remote, job = (handoff[key] for key in ("repository", "remote", "job"))
            source = f"""schema_version = 1
machine = {json.dumps(platform.node())}
state_dir = {json.dumps(str(root / "state"))}
[repositories.{alias}]
path = {json.dumps(str(repo))}
remote = {json.dumps(remote)}
personas = ["testing-integration-review"]
[jobs.{job}]
repository = {json.dumps(alias)}
scope = "bounded operational investigation"
delivery = "pr"
max_issues = 1
max_filed_issues = 1
selection = "all"
refresh = "remote-default"
[jobs.{job}.model_policy.roles.investigator]
model = "fixture-investigator"
reasoning_effort = "medium"
"""
            config.write_text(source)
            real_command = cycle_module.command
            calls = []

            def transport(argv):
                calls.append(argv)
                if argv[0] == "gh":
                    assert argv[:2] == ["gh", "api"]
                    assert not set(argv) & {"--method", "-X", "-f", "-F", "--input"}, "unexpected provider write"
                    endpoint = argv[-1]
                    identity = "/".join(cycle_module.github_identity(remote)[1:])
                    assert endpoint == "repos/" + identity or endpoint.startswith("repos/" + identity + "/"), (
                        "alias replaced provider repository identity"
                    )
                    if "/pulls?" in endpoint:
                        return "[[]]"
                    if "/issues?" in endpoint:
                        return json.dumps(
                            [
                                [
                                    {
                                        "number": 7,
                                        "state": "open",
                                        "html_url": f"https://github.com/{identity}/issues/7",
                                        "title": "Known fixture issue",
                                        "body": "Known defect and repair plan",
                                        "updated_at": "2026-10-25T00:00:00Z",
                                    }
                                ]
                            ]
                        )
                    if "/issues/7/comments?" in endpoint:
                        return "[[]]"
                    # Newer adapters may establish stable repository identity.
                    if endpoint == "repos/" + identity:
                        return json.dumps(
                            {"id": 101, "node_id": "fixture-101", "full_name": identity, "archived": False}
                        )
                    raise AssertionError("unexpected provider endpoint: " + endpoint)
                if "ls-remote" in argv:
                    return f"ref: refs/heads/main\tHEAD\n{head}\tHEAD"
                if "fetch" in argv:
                    ref = argv[-1].split(":", 1)[1]
                    return real_command(["git", "-C", str(repo), "update-ref", ref, head])
                return real_command(argv)

            # The launcher's graph probe would reach the real per-user graph runtime; substitute its report.
            probe = [sys.executable, "-c", 'print(\'{"state": "available"}\')']
            with (
                patch.object(cycle_module, "command", side_effect=transport),
                patch.object(cycle_module, "graph_probe_argv", create=True, side_effect=lambda root: probe),
            ):
                cycle = cycle_module.Cycle(config, job, "intake", repository=alias)
                try:
                    summary = cycle.summary()
                    assert summary["repair_allowed"] is False
                    assert summary["repair"]["permission"] == "report-only"
                    assert summary["repositories"][0]["required_reports"] == ["investigator"]
                    assert summary["repositories"][0]["configuration"]["remote"] == remote
                    assert cycle.resolved["selection"]["job"] == job
                    assert cycle.receipt["repositories"][alias]["preparation"] == "ready"
                    for operation in (
                        {"op": "acquire-repair", "repositories": [alias]},
                        {"op": "select", "issues": [{"id": "forbidden", "repository": alias, "summary": "forbidden"}]},
                    ):
                        try:
                            cycle.handle(operation)
                        except cycle_module.CycleError as error:
                            assert "report-only" in str(error)
                        else:
                            raise AssertionError("intake granted repair authority")
                    cycle.handle({"op": "select", "issues": []})
                    report = cycle.run_dir / "investigation.md"
                    report.write_text(
                        "Known issue 7 reproduces; retain existing repair plan. No new filing or service replay."
                    )
                    cycle.handle(
                        {
                            "op": "record",
                            "repository": alias,
                            "status": "deferred",
                            "reason": "Known issue awaits dedicated repair",
                            "reviewed_head": head,
                            "reports": {"investigator": str(report)},
                            "issues": [],
                            "prs": [],
                            "pending": [],
                            "pending_resolutions": [],
                            "deferred_findings": [],
                            "filed_issues": [],
                            "completion_assessments": [],
                            "issue_backlog": [
                                {"number": 7, "status": "pending", "reason": "Verified duplicate retains existing plan"}
                            ],
                        }
                    )
                    finished = cycle.handle({"op": "finish"})
                    assert finished["status"] == "completed-with-deferrals"
                    receipt = json.loads(Path(finished["receipt_path"]).read_text())
                    assert receipt["records"][alias]["filed_issues"] == []
                    assert receipt["records"][alias]["prs"] == []
                finally:
                    if not cycle.closed:
                        cycle.close("incomplete", "fixture cleanup")
                # Configuration failures must happen before any provider transport.
                for broken, expected in (
                    (source.replace("schema_version = 1", "schema_version = 99"), "schema_version"),
                    (source.replace(remote, "https://github.com/fixture/wrong-owner.git"), "configured URL"),
                ):
                    config.write_text(broken)
                    before = len(calls)
                    try:
                        cycle_module.Cycle(config, job, "intake", repository=alias)
                    except ValueError as error:
                        assert expected in str(error), str(error)
                    else:
                        raise AssertionError("invalid configuration accepted")
                    assert not any(call[0] == "gh" or "ls-remote" in call for call in calls[before:])
                config.write_text(source)
                before = len(calls)
                try:
                    cycle_module.Cycle(config, job, "intake", repository="outside-configured-routes")
                except ValueError as error:
                    assert "repository must belong" in str(error)
                else:
                    raise AssertionError("out-of-route owner accepted")
                assert not any(call[0] == "gh" or "ls-remote" in call for call in calls[before:])
            results.append(
                {
                    "entrypoint": handoff["entrypoint"],
                    "job": job,
                    "repository": alias,
                    "remote": remote,
                    "status": "passed",
                    "head": head,
                }
            )
    return {
        "interface_version": 1,
        "results": results,
        "boundary": "real resolver/resident/provider parsing; outbound Git transport and GitHub responses are fixtures",
        "limitations": ["agent adherence and operational effects are outside this deterministic boundary"],
    }


if __name__ == "__main__":
    # Fixture repositories must not inherit signing or URL rewrites from the caller's Git configuration.
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoffs", required=True)
    parser.add_argument("--review-root", required=True)
    args = parser.parse_args()
    print(json.dumps(run(json.loads(Path(args.handoffs).read_text()), args.review_root), indent=2))
