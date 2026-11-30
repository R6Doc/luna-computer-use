import argparse
import json
import sys

from . import agent, mac


def probe():
    """Validate the two assumptions: (A) screenshots as image_url work, (B) tool calls come back structured."""
    c = agent.client()
    print(f"server: {agent.BASE_URL}  model: {agent.MODEL}")
    shot = mac.screenshot_b64()
    r = c.chat.completions.create(model=agent.MODEL, max_tokens=1024, messages=[
        agent.image_msg("Describe what is on this screen in two sentences, and name the frontmost app.", shot)])
    print("\n[A] VISION:\n", r.choices[0].message.content)
    r = c.chat.completions.create(model=agent.MODEL, max_tokens=2048, tools=agent.TOOLS, messages=[
        {"role": "system", "content": agent.SYSTEM},
        agent.image_msg("Task: open Safari.", shot)])
    msg = r.choices[0].message
    print("\n[B] TOOL CALLING:")
    print("  native tool_calls:", bool(msg.tool_calls))
    print("  parsed:", agent.parse_tool_call(msg))
    if not agent.parse_tool_call(msg):
        print("  raw content:", (msg.content or "")[:500])
        print("  -> try starting llama-server with --jinja")


def main():
    p = argparse.ArgumentParser(prog="luna")
    p.add_argument("command", choices=["probe", "shot", "run"])
    p.add_argument("task", nargs="?")
    p.add_argument("--auto", action="store_true", help="skip per-action confirmation")
    p.add_argument("--max-steps", type=int, default=25)
    a = p.parse_args()
    if a.command == "shot":
        open("/tmp/luna_shot.jpg", "wb").write(__import__("base64").b64decode(mac.screenshot_b64()))
        print("saved /tmp/luna_shot.jpg  screen points:", mac.screen_size())
    elif a.command == "probe":
        probe()
    else:
        if not a.task:
            sys.exit("usage: luna run 'task'")
        try:
            print(agent.run(a.task, a.max_steps, a.auto))
        except KeyboardInterrupt:
            print("\nSTOPPED (Ctrl-C)")


main()
