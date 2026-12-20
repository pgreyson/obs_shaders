#!/usr/bin/env python3
"""camera_feedback — a mono frame with both eyes of a stereo camera laid over each other, as a
feedback source for the synth. Lives in MAIN as scene `camera_feedback` (the Blackmagic boxes
feed one OBS instance each, and the virtual camera is taken by main's program, so a separate
instance cannot share the cameras). Nothing is rendered until a projector shows the scene.

  camera_feedback.py setup              create the scene, its camera items and filters (idempotent)
  camera_feedback.py status
  camera_feedback.py use stage|room     which camera
  camera_feedback.py set KEY=VALUE ...  mode=0..4 (average/add/screen/lighten/difference),
                                        converge_px, balance, gain
  camera_feedback.py monitors           displays OBS can project on
  camera_feedback.py open N             fullscreen projector of the scene on monitor index N
  camera_feedback.py shot [FILE]        save the frame as a picture

Note: the STAGE picture arrives after main's `camera` filter (key, mask, window), because that
filter sits on the input itself; the room picture is the raw camera.
Run with control_bridge/.venv/bin/python3.
"""
import asyncio, base64, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import simpleobsws
import frame_log as fl

SCENE = "camera_feedback"
CAMS = {"stage": "StereoPi stage", "room": "StereoPi room"}
FLIP = {"room": True}            # the room rig hangs upside down (same flip as main's `room` scene)
SHADER = os.path.join(HERE, "..", "sbs_overlay.shader")


async def call(ws, req, data=None, ok=True):
    r = await ws.call(simpleobsws.Request(req, data or {}))
    if ok and not r.ok():
        raise SystemExit(f"{req}: {r.requestStatus.comment}")
    return r.responseData or {}


async def items(ws):
    r = await call(ws, "GetSceneItemList", {"sceneName": SCENE})
    return {i["sourceName"]: i for i in r["sceneItems"]}


async def setup(ws):
    scenes = [s["sceneName"] for s in (await call(ws, "GetSceneList"))["scenes"]]
    if SCENE not in scenes:
        await call(ws, "CreateScene", {"sceneName": SCENE})
    have = await items(ws)
    for key, src in CAMS.items():
        if src not in have:
            r = await call(ws, "CreateSceneItem", {"sceneName": SCENE, "sourceName": src,
                                                   "sceneItemEnabled": key == "stage"})
            iid = r["sceneItemId"]
        else:
            iid = have[src]["sceneItemId"]
        f = -1.0 if FLIP.get(key) else 1.0
        await call(ws, "SetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": iid, "sceneItemTransform": {
            "positionX": 0.0, "positionY": 0.0, "alignment": 5, "rotation": 0.0, "scaleX": f, "scaleY": f,
            "boundsType": "OBS_BOUNDS_STRETCH", "boundsAlignment": 0, "boundsWidth": 1920.0, "boundsHeight": 1080.0,
            "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0}})
    filters = [f["filterName"] for f in (await call(ws, "GetSourceFilterList", {"sourceName": SCENE}))["filters"]]
    if "sbs overlay" not in filters:
        await call(ws, "CreateSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay", "filterKind": "shader_filter",
                   "filterSettings": {"from_file": True, "shader_file_name": os.path.abspath(SHADER)}})
    if "crop to 1920" not in filters:
        await call(ws, "CreateSourceFilter", {"sourceName": SCENE, "filterName": "crop to 1920", "filterKind": "crop_filter",
                   "filterSettings": {"relative": True, "left": 0, "top": 0, "right": 1920, "bottom": 0}})
    await call(ws, "SetSourceFilterIndex", {"sourceName": SCENE, "filterName": "sbs overlay", "filterIndex": 0})


async def status(ws):
    have = await items(ws)
    print("camera:", ", ".join(k for k, s in CAMS.items() if have.get(s, {}).get("sceneItemEnabled")) or "none")
    for f in (await call(ws, "GetSourceFilterList", {"sourceName": SCENE}))["filters"]:
        st = {k: v for k, v in f["filterSettings"].items() if k not in ("shader_text", "shader_file_name", "from_file")}
        print(f"  {f['filterName']}: enabled={f['filterEnabled']} {st}")


async def main():
    a = sys.argv[1:] or ["status"]
    ws = await fl.connect()
    try:
        if a[0] == "setup":
            await setup(ws); await status(ws)
        elif a[0] == "status":
            await status(ws)
        elif a[0] == "use":
            have = await items(ws)
            for k, s in CAMS.items():
                await call(ws, "SetSceneItemEnabled", {"sceneName": SCENE, "sceneItemId": have[s]["sceneItemId"],
                                                       "sceneItemEnabled": k == a[1]})
            await status(ws)
        elif a[0] == "set":
            st = {}
            for kv in a[1:]:
                k, v = kv.split("=", 1)
                st[k] = int(v) if k == "mode" else float(v)
            await call(ws, "SetSourceFilterSettings", {"sourceName": SCENE, "filterName": "sbs overlay",
                                                       "filterSettings": st, "overlay": True})
            await status(ws)
        elif a[0] == "monitors":
            for m in (await call(ws, "GetMonitorList"))["monitors"]:
                print(m["monitorIndex"], m["monitorName"], f"{m['monitorWidth']}x{m['monitorHeight']}")
        elif a[0] == "open":
            await call(ws, "OpenSourceProjector", {"sourceName": SCENE, "monitorIndex": int(a[1])})
        elif a[0] == "shot":
            out = a[1] if len(a) > 1 else "/tmp/camera_feedback.png"
            r = await call(ws, "GetSourceScreenshot", {"sourceName": SCENE, "imageFormat": "png"})
            open(out, "wb").write(base64.b64decode(r["imageData"].split(",")[1]))
            print(out)
        else:
            raise SystemExit(__doc__)
    finally:
        await ws.disconnect()

asyncio.run(main())
