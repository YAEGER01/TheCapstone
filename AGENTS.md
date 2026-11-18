# Agent Rules

## Execution speed and tool use

- Do not run broad exploratory searches or read files that are not directly required for the requested change.
- Go straight to the requested edit or database action.
- Make the change first, then verify **once** afterward. Do not repeat verification passes.
- Only add extra tool calls if the first attempt fails or a destructive action needs a single pre-action safety check.
- Do not investigate UI code for a database-only task unless the user explicitly asks.
- Keep the final response short: what changed, final state, and backup path when relevant.

## Shell

- Never use Bash. The user is on Windows PowerShell.
- Use PowerShell-native commands and syntax (`Get-ChildItem`, `Select-String`, `Get-Content`, `$env:VAR`, etc.) to avoid quoting and parsing errors.
- Do not invoke `bash -c` or Unix-only utilities.
