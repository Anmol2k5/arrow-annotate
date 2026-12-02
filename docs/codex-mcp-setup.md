# Codex MCP setup

Arrow exposes a local MCP (Model Context Protocol) server so Codex can retrieve
the latest Arrow change request and screenshots without any copy-paste.

## Start the server

The server speaks JSON-RPC 2.0 over stdio:

```bash
python -m arrow.mcp.server
```

The desktop app and the MCP server use `ARROW_HOME` (default `~/.arrow`).
Set the same `ARROW_HOME` for both if you use a custom location.

## Register with Codex

Use the full path to Arrow's virtual environment and add the Arrow checkout
to Python's module search path. This lets Codex launch the server while
working in a different repository:

```powershell
codex mcp add arrow --env "PYTHONPATH=C:\path\to\arrow-annotate" -- "C:\path\to\arrow-annotate\.venv\Scripts\python.exe" -m arrow.mcp.server
codex mcp get arrow
```

Restart the Codex session after registering Arrow. For grouped captures, ask
Codex for the latest Arrow task. It can call `arrow_get_latest_task` for the
manifest and `arrow_get_capture_image` for each capture.

## Available tools

Read-only:

- `arrow_get_latest_change_request`
- `arrow_get_change_request`
- `arrow_list_change_requests`
- `arrow_get_capture_metadata`
- `arrow_get_project_context`
- `arrow_get_source_context`
- `arrow_get_destination_context`

Controlled mutation (status only — never OS actions):

- `arrow_mark_started`
- `arrow_mark_completed`
- `arrow_mark_failed`
- `arrow_add_agent_note`

## Available resources

Screenshot assets are exposed as MCP resources:

```
arrow://captures/{capture_id}/raw
arrow://captures/{capture_id}/annotated
arrow://captures/{capture_id}/context-crop
arrow://captures/{capture_id}/source-crop
arrow://captures/{capture_id}/destination-crop
```

## Workflow

1. Create a request in Arrow.
2. In Codex, say: "Implement the latest Arrow request."
3. Codex calls `arrow_get_latest_change_request`, reads the screenshots, edits
   your repository, and reports status via `arrow_mark_started` /
   `arrow_mark_completed`.
