"""The operations command line: `python -m app.operations <area> <command>` (ADR-0074).

It runs from a controlled environment with the deployed version, never attached to the process
serving the application, and uses the application's services with an explicit operator context.
`docs/operations.md` says how to launch it, what each command guarantees and its exit codes.
"""
