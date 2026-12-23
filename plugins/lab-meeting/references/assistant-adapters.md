# Assistant adapters

The review instructions name capabilities, not one assistant product. This table
maps each capability name to the host application that runs the agent. It changes
no command, path, protocol or authorization. "Not mapped yet" means no verified
equivalent is recorded; report that capability gap.

| Capability | Under Codex | Under Claude | Under Antigravity | Notes |
| --- | --- | --- | --- | --- |
| the agent | Codex agent | Claude | Antigravity agent | The reader of these instructions. |
| host application | Codex (CLI or ChatGPT desktop app) | Claude Code or Claude desktop app | Antigravity (App or `agy` CLI) | Each loads this plugin's skills and its MCP server when a session opens. |
| host application identifier | `codex` | `claude` | `antigravity` | Passed as `--host-application` or `REVIEW_CYCLE_HOST_APPLICATION` to the command that starts a run and used as the `model_policy.hosts` key. Absent means recorded as `unknown`. |
| session | Thread or conversation | Session | Conversation | The place a job runs. |
| schedule update | The app's native scheduling tool (`automation_update`) | Scheduled tasks (`update_scheduled_task`) | Scheduled sidecar (`sidecar.json` under the user config `sidecars/` directory, enabled by the user in Automations) | The launcher registers no schedule; the central configuration records intent only. |
| repository instruction file | `AGENTS.md` | `CLAUDE.md` | `AGENTS.md` (and `GEMINI.md`) | Read whichever the reviewed repository provides, and their equivalents. |
