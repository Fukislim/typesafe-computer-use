# Voice

`clicker-listen` turns a spoken goal into a run. Hold the hotkey, say the goal, let go: the run
drives the screen under the policy the command was started with, and the answer is spoken with
the system voice. Pressing the hotkey during a run stops it before its next step. macOS only.

```
uv sync --extra voice
uv run clicker-listen --allow-app "Google Chrome" --allow-domain example.com
```

It reads `.env` from the directory it starts in, like `clicker`, for the decision model and the
writer. Ctrl-C quits.

## What stays on this Mac

Speech is recognised on the device or not at all: a Mac that cannot recognise its language
locally refuses to start, and nothing said is sent anywhere or saved. The keyboard tap only
listens, so the hotkey still reaches the app in front. The run folder holds what any run holds
([run folder](run-folder.md)), with the recognised goal as its goal.

## Permissions

The terminal that runs it needs four, each under System Settings > Privacy & Security:

| permission | for |
|---|---|
| Accessibility | acting on the screen, as for `clicker --act` |
| Input Monitoring | seeing the hotkey while another app is in front |
| Microphone | hearing the goal |
| Speech Recognition | recognising it on the device |

Microphone and Speech Recognition are asked for when the command starts. If the language is
missing, download it under Keyboard > Dictation.

## Policy

The same flags as [`clicker-mcp`](mcp.md#policy), with the same default of allowing nothing:
started with no flags, every action of a run is refused.

| flag | default | meaning |
|---|---|---|
| `--allow-app APP` | none | an app runs may act in; repeat for more |
| `--allow-domain DOMAIN` | none | a site runs may open and act on, subdomains included |
| `--refuse KIND` | none | an action kind never carried out, such as `type_text` |
| `--max-steps` | 20 | the most steps one run takes |
| `--max-seconds` | 300 | the longest one run takes |
| `--expires-in HOURS` | never | no run takes a step once this many hours have passed since it started listening |
| `--hotkey` | `right_option` | `right_option` or `left_option` |
| `--runs` | `runs/` | where run folders go |
