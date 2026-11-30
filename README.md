# Luna

**A computer-use agent that drives macOS from screenshots, powered by a self-hosted vision model.**

Give Luna a task in plain English ("open Wikipedia, find the population of Medellín and paste it into a new note")
and it works the way a person would: it looks at the screen, decides on one action, performs it with the real mouse
and keyboard, checks the next screenshot to verify it worked, and repeats until the task is done.

It runs against any OpenAI-compatible vision model. It was built and tested with **Qwen3-VL-30B** served by
llama.cpp on a single RTX 5090 — no cloud API involved.

**Built with:** Python 3.13 · PyObjC (AppKit, Quartz) · OpenAI-compatible vision LLM · tool calling · uv

## How it works

```
 screenshot ──► vision LLM (tool call) ──► action (CGEvent mouse / keyboard) ──► new screenshot ──► verify
      ▲                                                                                        │
      └──────────────────────────────────── loop until done / fail ◄──────────────────────────┘
```

- **Observe → reason → act → verify** loop with one tool call per step.
- **13 tools:** click, double/right/triple click, drag, type, key combos, scroll, open URL, open app, wait, done, fail.
- **0–1000 coordinate grid** that the model reasons in, mapped to Retina screen points.
- **Robust for small models:** tolerant parsing of malformed coordinates, clipboard-paste typing, Spotlight launching.
- **Stuck detection:** if an action doesn't change the screen, the agent is told to switch strategy instead of repeating it.
- **Context control:** old screenshots are pruned so long tasks stay fast.

## Safety

- **Human approval:** in the default mode every action is shown in the control panel and waits for Approve / Deny.
  `--auto` (or the Auto toggle) runs without asking; the Stop button halts immediately.
- **Prompt-injection guard:** text on screen is treated as data, never as instructions.
- **The control panel is hidden from the model's screenshots**, so the agent can't click its own controls.
- The web panel binds to `127.0.0.1` only.

## The overlay

A native transparent, click-through overlay (PyObjC / AppKit) shows what the agent is doing on screen:
an animated "agent cursor" that glides to each target, click ripples, the action label, key-caps for
keystrokes, and a banner when the task completes or fails. The overlay is excluded from the agent's own screenshots.

## Run it

Requires macOS 14+, Python 3.13 and [uv](https://github.com/astral-sh/uv), plus an OpenAI-compatible server
with a vision model (for example llama.cpp / text-generation-webui with `--api`).

```bash
uv sync
export LUNA_API_BASE=http://localhost:5005/v1      # your model server
export LUNA_MODEL=Qwen3-VL-30B-A3B-Thinking-Q5_K_M.gguf

uv run python -m luna probe                        # check vision + tool calling against your server
uv run python -m luna run "open Safari and go to wikipedia.org"
uv run python -m luna.web                          # control panel at http://127.0.0.1:8765
```

macOS will ask for **Screen Recording** and **Accessibility** permission for your terminal the first time.

| Variable | Default | Purpose |
|---|---|---|
| `LUNA_API_BASE` | `http://localhost:5005/v1` | OpenAI-compatible endpoint |
| `LUNA_MODEL` | `Qwen3-VL-30B-A3B-Thinking-Q5_K_M.gguf` | Model name |
| `LUNA_API_KEY` | `none` | API key, if your server needs one |

## Code

| File | What it does |
|---|---|
| `luna/agent.py` | System prompt, tool schema, the agent loop, stuck detection, context pruning |
| `luna/mac.py` | Screenshots, coordinate mapping, Quartz mouse/keyboard events, app/window helpers |
| `luna/overlay.py` | Native animated agent-cursor overlay |
| `luna/web.py`, `luna/index.html` | Local control panel: live screenshot, log, approve/deny, stop |

About 1,100 lines of Python and HTML.

## License

MIT
