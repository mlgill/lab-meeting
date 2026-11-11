# Assistant adapters

The review instructions name capabilities, not one assistant product. This table
maps each capability name to the host application that runs the agent. It changes
no command, path, protocol or authorization. "Not mapped yet" means no verified
equivalent is recorded; report that capability gap instead of substituting
disconnected invocations.

| Capability | Under Codex | Under Claude | Notes |
| --- | --- | --- | --- |
| the agent | Codex agent | Claude | The reader of these instructions. |
| host application | Codex (CLI or ChatGPT desktop app) | Claude Code or Claude desktop app | Both load this plugin's skills and its MCP server when a session opens. |
| host application identifier | `codex` | `claude` | Passed as `--host-application` or `REVIEW_CYCLE_HOST_APPLICATION` to the cycle launcher and used as the `model_policy.hosts` key. Absent means recorded as `unknown`. |
| session | Thread or conversation | Session | The place a job runs. A resident process's `session_id` is a terminal identifier, not this. |
| interactive terminal session | `exec_command` with `tty: true`, then `write_stdin` on the returned `session_id` (`functions.exec` recipes) | Start the launcher as a background command: `tail -n +1 -f REQUESTS.jsonl \| uv run --no-project PLUGIN_ROOT/scripts/review-cycle.py MODE --config CONFIG --job JOB --host-application claude > RESPONSES.jsonl`. Append one JSON request per line to `REQUESTS.jsonl`; each response is the next line of `RESPONSES.jsonl`. `PLUGIN_ROOT` is the newest version directory under `~/.claude/plugins/cache/mlgill-agent-plugins/thermonuclear-code-review/`. | The resident launcher needs one process with stdin kept open across calls. A file-fed pipe satisfies this and drove a real weekly run on 2026-11-11. A client with a kept-open pipe is also valid. |
| schedule update | The app's native scheduling tool (`automation_update`) | Scheduled tasks (`update_scheduled_task`) | The launcher registers no schedule; the central configuration records intent only. |
| repository instruction file | `AGENTS.md` | `CLAUDE.md` | Read whichever the reviewed repository provides, and their equivalents. |
