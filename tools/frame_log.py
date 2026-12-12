#!/usr/bin/env python3
"""frame_log — record main's render cost over time, so settings can be compared over minutes.

Every PERIOD seconds one CSV row goes to ~/Library/Logs/obs_frame_time.csv:
  time, fps, mean frame ms over the period, skipped frames, total frames, state
`state` is a short description of what was on: camera layers and the stage camera's key/fill
settings (the things that move the frame time). Skipped/total are exact counters from OBS;
the frame time is OBS's own running average sampled once a second.

  frame_log.py                 run the logger (started by launch_dual.sh)
  frame_log.py ab NAME=JSON... [--secs 20] [--rounds 3] [--source "StereoPi stage"] [--filter camera]
        A/B test on the live picture: cycles the variants (filter settings overlaid on the
        current ones), interleaved over several rounds so drift cancels, restores the original
        settings, and prints mean ms and skipped % per variant. Example:
        frame_log.py ab as_is={} fill0='{"fill_radius":0}' keyoff='{"key_enable":false}'
"""
import asyncio, json, os, sys, time
import simpleobsws, yaml

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = yaml.safe_load(open(os.path.join(HERE, "..", "control_bridge", "config.yaml")))["obs_instances"]["viture"]
OUT = os.path.expanduser("~/Library/Logs/obs_frame_time.csv")
PERIOD = 10.0
STAGE = ("StereoPi stage", "camera")


async def connect():
    ws = simpleobsws.WebSocketClient(url=f"ws://{CFG.get('host', 'localhost')}:{CFG['port']}", password=CFG["password"])
    await ws.connect(); await ws.wait_until_identified()
    return ws


async def call(ws, t, d=None):
    r = await ws.call(simpleobsws.Request(t, d))
    return r.responseData if r.ok() else None


async def window(ws, secs):
    """(mean ms, skipped, total, fps) over `secs` seconds."""
    a = await call(ws, "GetStats"); ms = []
    t_end = time.time() + secs
    while time.time() < t_end:
        await asyncio.sleep(1.0)
        s = await call(ws, "GetStats"); ms.append(s["averageFrameRenderTime"])
    return sum(ms) / len(ms), s["renderSkippedFrames"] - a["renderSkippedFrames"], s["renderTotalFrames"] - a["renderTotalFrames"], s["activeFps"]


async def state(ws):
    items = await call(ws, "GetSceneItemList", {"sceneName": "Scene"}) or {"sceneItems": []}
    on = [i["sourceName"] for i in items["sceneItems"] if i["sceneItemEnabled"] and i["sourceName"] in ("stage", "room")]
    f = await call(ws, "GetSourceFilter", {"sourceName": STAGE[0], "filterName": STAGE[1]})
    st = (f or {}).get("filterSettings", {})
    key = f"key={int(bool(st.get('key_enable')))} fill={st.get('fill_radius', '?'):g}/{st.get('fill_steps', '?'):g}" if f and f.get("filterEnabled") else "filter=off"
    return "+".join(on or ["none"]) + " " + key


async def log():
    new = not os.path.exists(OUT)
    while True:
        try:
            ws = await connect()
            with open(OUT, "a") as fh:
                if new:
                    fh.write("time,fps,frame_ms,skipped,total,state\n"); new = False
                while True:
                    ms, sk, tot, fps = await window(ws, PERIOD)
                    fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{fps:.1f},{ms:.1f},{sk},{tot},{await state(ws)}\n"); fh.flush()
        except Exception as e:   # main relaunching: wait and reconnect
            print(time.strftime("%H:%M:%S"), "reconnecting:", repr(e)[:120], flush=True)
            await asyncio.sleep(10)


async def ab(argv):
    opt = {"--secs": 20.0, "--rounds": 3, "--source": STAGE[0], "--filter": STAGE[1]}
    variants = []
    i = 0
    while i < len(argv):
        if argv[i] in opt:
            opt[argv[i]] = type(opt[argv[i]])(argv[i + 1]); i += 2
        else:
            n, _, j = argv[i].partition("="); variants.append((n, json.loads(j or "{}"))); i += 1
    ws = await connect()
    src, flt = opt["--source"], opt["--filter"]
    cur = (await call(ws, "GetSourceFilter", {"sourceName": src, "filterName": flt}))["filterSettings"]
    keys = {k for _, v in variants for k in v}
    orig = {k: cur[k] for k in keys if k in cur}
    setf = lambda d: call(ws, "SetSourceFilterSettings", {"sourceName": src, "filterName": flt, "filterSettings": d, "overlay": True})
    res = {n: [] for n, _ in variants}
    try:
        for r in range(int(opt["--rounds"])):
            for n, v in (variants if r % 2 == 0 else variants[::-1]):
                await setf(orig); await setf(v); await asyncio.sleep(3.0)
                res[n].append(await window(ws, opt["--secs"]))
    finally:
        await setf(orig)
    for n, _ in variants:
        ms = [x[0] for x in res[n]]; sk = sum(x[1] for x in res[n]); tot = sum(x[2] for x in res[n])
        print(f"{n:16s} {sum(ms) / len(ms):5.1f} ms  (rounds: {' '.join('%.1f' % m for m in ms)})  skipped {100.0 * sk / max(tot, 1):4.1f}%")
    await ws.disconnect()


if __name__ == "__main__":
    asyncio.run(ab(sys.argv[2:]) if len(sys.argv) > 1 and sys.argv[1] == "ab" else log())
