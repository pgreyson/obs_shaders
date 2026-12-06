#!/usr/bin/env python3
"""stage_view — look at a camera scene in the Viture without putting it on air.

Opens an OBS *source projector* of main's nested `stage` (or `room`) scene. A projector is only
a view: the program output, the streams, the recordings and the virtual camera are untouched, and
the scene's layer in `Scene` can stay off. No extra OBS instance, so no extra memory and no fight
over the Blackmagic device. The scene is 3840x1080 full SBS with its `camera` filter applied, i.e.
exactly what the layer would look like on air.

  open [stage|room] [--monitor NAME]   fullscreen on the first monitor whose name contains NAME
                                       (default VITURE); a window if no such monitor is connected
  close                                close every projector window of the main instance
  monitors                             list the monitors OBS can see

Run with: control_bridge/.venv/bin/python3 tools/stage_view.py open
"""
import argparse, asyncio, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "control_bridge"))
import yaml, simpleobsws  # noqa: E402

PORT = 4455


async def obs():
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "control_bridge", "config.yaml")))
    ws = simpleobsws.WebSocketClient(url=f"ws://127.0.0.1:{PORT}",
                                     password=cfg["obs_instances"]["viture"]["password"])
    await ws.connect()
    await ws.wait_until_identified()
    return ws


async def call(ws, typ, data=None):
    r = await ws.call(simpleobsws.Request(typ, data or {}))
    if not r.ok():
        raise SystemExit(f"{typ}: {r.requestStatus.comment}")
    return r.responseData or {}


async def cmd_open(a):
    ws = await obs()
    mons = (await call(ws, "GetMonitorList"))["monitors"]
    hit = [m for m in mons if a.monitor.lower() in m["monitorName"].lower()]
    idx = hit[0]["monitorIndex"] if hit else -1
    await call(ws, "OpenSourceProjector", {"sourceName": a.scene, "monitorIndex": idx})
    await ws.disconnect()
    if hit:
        print(f"'{a.scene}' fullscreen on {hit[0]['monitorName']}  (Esc on that display, or `close`, ends it)")
    else:
        print(f"no monitor matching {a.monitor!r} ({[m['monitorName'] for m in mons]}): opened '{a.scene}' in a window")


async def cmd_monitors(_):
    ws = await obs()
    for m in (await call(ws, "GetMonitorList"))["monitors"]:
        print(m["monitorIndex"], m["monitorName"], f'{m["monitorWidth"]}x{m["monitorHeight"]}')
    await ws.disconnect()


async def cmd_close(_):
    pid = subprocess.run(["pgrep", "-f", f"websocket_port {PORT}"], capture_output=True, text=True).stdout.split()
    if not pid:
        raise SystemExit(f"no OBS instance on ws :{PORT}")
    # obs-websocket cannot close projectors; press each projector window's close button instead
    script = f'''
tell application "System Events"
  set n to 0
  repeat with p in (every process whose unix id is {pid[0]})
    repeat with w in (every window of p whose name contains "Projector")
      try
        click (first button of w whose subrole is "AXCloseButton")
        set n to n + 1
      on error
        try
          perform action "AXRaise" of w
          key code 53
          set n to n + 1
        end try
      end try
    end repeat
  end repeat
  return n
end tell'''
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    print("closed projector windows:", r.stdout.strip() or r.stderr.strip())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("scene", nargs="?", default="stage", choices=["stage", "room"])
    o.add_argument("--monitor", default="VITURE")
    sub.add_parser("close")
    sub.add_parser("monitors")
    a = ap.parse_args()
    asyncio.run({"open": cmd_open, "close": cmd_close, "monitors": cmd_monitors}[a.cmd](a))


if __name__ == "__main__":
    main()
