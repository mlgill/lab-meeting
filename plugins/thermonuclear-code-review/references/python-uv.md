# Python and uv projects

Apply these rules when the reviewed change touches Python.

- Follow the repository's existing `uv` project setup when present, using the task's isolated worktree/environment rather than another checkout's or a running service's environment. Use [test preparation](test-preparation.md) for missing declared dependencies; do not install packages with ad hoc `pip` commands.
- Follow PEP 8 import placement: imports belong near the top after the module docstring and any `__future__` imports, grouped as standard library, third party, and local imports.
- Treat repeated or nested local imports as a design smell. Allow a local import for a concrete reason such as an optional dependency, proven import cycle, platform-specific behavior, or measured startup cost.
- Expect dependencies to be declared in project metadata, not installed ad hoc.
