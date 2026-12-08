# MCP server

`clicker-mcp` serves the engine over the Model Context Protocol on stdio, so an agent in any
language can see and drive this computer through three tools.

```
uv sync --extra mcp
uv run clicker-mcp --allow-app "Google Chrome" --allow-domain example.com
```

It reads `.env` from the directory it starts in, like `clicker`, for the decision model and the
writer.

## Tools

| tool | does | returns |
|---|---|---|
| `inspect_screen` | reads the display the frontmost window is on | its app, its URL in a browser, every item in reading order |
| `run_task(goal, act=false, steps=15)` | drives the computer toward the goal | outcome, the writer's answer, actions, run folder, the end of the run log |
| `stop` | ends the run in progress before its next step | what it did |

`run_task` is a dry run unless the call passes `act=true` and the server was started with
`--allow-act`: the first decision is made and reported, and nothing is touched. One run goes at
a time; a second call while one runs is refused.

## Policy

Every call goes through the server's policy ([security](security.md)). With no flags it allows
nothing: `inspect_screen` is refused and every action is refused.

| flag | default | meaning |
|---|---|---|
| `--allow-app APP` | none | an app runs may read and act in; repeat for more |
| `--allow-domain DOMAIN` | none | a site runs may open, read and act on, subdomains included |
| `--refuse KIND` | none | an action kind never carried out, such as `type_text` |
| `--allow-act` | off | lets `run_task` act when a call asks for it |
| `--max-steps` | 30 | the most steps one run takes |
| `--max-seconds` | 300 | the longest one run takes |
| `--expires-in HOURS` | never | no run takes a step once this many hours have passed since the server started |
| `--runs` | `runs/` | where run folders go |

The server has no person to confirm with, so anything outside the lists is refused.

## Add it to a client

Claude Code:

```
claude mcp add clicker -- uv run --directory /path/to/typesafe-computer-use clicker-mcp --allow-app "Google Chrome" --allow-domain example.com
```

Any client that takes a JSON server list:

```json
{
  "mcpServers": {
    "clicker": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/typesafe-computer-use", "clicker-mcp",
               "--allow-app", "Google Chrome", "--allow-domain", "example.com"]
    }
  }
}
```

The terminal or app that starts the server needs Screen Recording and Accessibility, as for
`clicker` itself. Moving the mouse into the top-left corner still aborts a run.
