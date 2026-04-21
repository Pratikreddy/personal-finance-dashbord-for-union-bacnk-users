# Tasks Completed

Use one entry per meaningful update.

Required fields:
- heading: `## <ISO timestamp> | <title>`
- `Tags:` using only `task`, `handoff`, `runbook`, `decision`, `scope`
- `Summary:`
- `Changed Paths:` comma-separated
- optional `Version:`
- optional `Readme:` markdown block
- optional `API:` markdown block
- optional `Changelog:` markdown block
- optional `Notes:` lines
- optional `Scope Entries:` lines in `kind | path_type | path` format
- optional `Runtime:` lines for ports, health check, and run command hint

Example format:

```md
    ## 2026-04-01T12:00:00+00:00 | Example update
    - Tags: task, handoff
    - Summary: Standardized the project docs.
    - Changed Paths: switchboard/core/README.md, switchboard/local/tasks-completed.md
    - Version: 1.1
    - Readme:
      ## Overview
      Standardized the project docs.
    - API:
      ## Surface
      Added `/health`.
    - Changelog:
      - Standardized the project docs.
    - Notes:
      - Added the first standard handoff.
    - Runtime:
      - expected_ports: 8010
      - healthcheck_command: curl http://127.0.0.1:8010/api/health
```

## 2026-04-21T15:10:00+05:30 | Bootstrap Switchboard node audit
- Tags: task, handoff, runbook, decision, scope
- Summary: Installed Switchboard node mode for the local finance app and recorded the current runtime and scope boundaries without handing root docs over to the framework.
- Changed Paths: switchboard/node.manifest.json, switchboard/local/tasks-completed.md
- Agent: Codex
- Tool: Switchboard 1.12.1
- Bootstrap Version: 1.12.1
- Notes:
  - This project stays a standalone local FastAPI plus Streamlit app under `unionbank_service`.
  - The sibling `statements/switchboard` checkout is only the helper/control-center install and is not part of this project tree.
  - Login is removed and the app runs as a single-user local workspace.
  - Background extraction jobs are live, month-based statement storage is enabled, and the explorer reads canonical transaction keys.
- Scope Entries:
  - repo | dir | /Users/p/Desktop/main/statements/unionbank_service/backend | true
  - repo | dir | /Users/p/Desktop/main/statements/unionbank_service/ui | true
  - repo | dir | /Users/p/Desktop/main/statements/unionbank_service/tests | true
  - repo | file | /Users/p/Desktop/main/statements/unionbank_service/start.command | true
  - doc | dir | /Users/p/Desktop/main/statements/unionbank_service/docs | true
  - doc | file | /Users/p/Desktop/main/statements/unionbank_service/plan.md | true
  - log | dir | /Users/p/Desktop/main/statements/unionbank_service/logs | true
  - exclude | dir | /Users/p/Desktop/main/statements/unionbank_service/data | true
  - exclude | dir | /Users/p/Desktop/main/statements/unionbank_service/input | true
  - exclude | dir | /Users/p/Desktop/main/statements/unionbank_service/archive | true
  - exclude | glob | .venv | true
  - exclude | glob | .venv311 | true
  - exclude | glob | .pids | true
- Runtime:
  - expected_ports: 8071, 8072
  - healthcheck_command: curl http://127.0.0.1:8071/health
  - run_command_hint: ./start.command
  - monitoring_mode: manual
  - notes: Backend serves FastAPI on 8071 and Streamlit UI on 8072 in local single-user mode.
