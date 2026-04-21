# Union Bank Service Switchboard Playbook

This is the only primary instruction file agents should rely on for normal work in this project.

## Ownership Rules

- `switchboard/core/` is framework-owned and replaced by Switchboard upgrades.
- `switchboard/local/tasks-completed.md` is the single canonical file agents should edit during normal work.
- Derived docs and evidence are generated from that canonical file on `switchboard node snapshot`.
- Root project docs such as `README.md`, `API.md`, and `CHANGELOG.md` are only rewritten when they are enabled in `switchboard/node.manifest.json` under `managed_docs`.
- If a root doc is not enabled there, Switchboard must not edit it.

## Required Entry Shape

- Heading: `## <ISO timestamp> | <title>`
- `Tags:` with only `task`, `handoff`, `runbook`, `decision`, `scope`
- `Summary:` one concise sentence
- `Changed Paths:` comma-separated paths

## Optional Blocks

- `Version:` single version string that becomes the canonical version source across derived docs
- `Readme:` markdown block for project overview/state
- `API:` markdown block for API-facing updates
- `Changelog:` markdown block for release-style deltas
- `Notes:` general details that do not belong in the other routed blocks
- `Scope Entries:` lines in `kind | path_type | path | enabled` format
- `Runtime:` lines for `expected_ports`, `healthcheck_command`, `run_command_hint`, `monitoring_mode`, and `notes`

## Canonical Workflow

1. Read this playbook.
2. Edit only `switchboard/local/tasks-completed.md` for normal updates.
3. Run `switchboard node snapshot --project-root <path>`.
4. Do not hand-edit derived docs unless explicitly instructed.

## Sync Rules

- Nodes do not call back into the control center.
- Nodes do not SSH into the control-center machine.
- Sync is always initiated from the control center.
- Control center may mirror scope, runtime, managed-doc configuration, and pull-bundle history into the node.
