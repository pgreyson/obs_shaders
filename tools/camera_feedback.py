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
  camera_feedback.py fill               stretch the overlay sideways so the picture fills the frame width
  camera_feedback.py reload             recompile sbs_overlay.shader after editing it
  camera_feedback.py auto               measure the eye offset and set converge_px (needs the
                                        depth_sidecar venv: numpy + cv2)
  camera_feedback.py save [N]           write camera, overlay settings and output display to
                                        obs_config/camera_feedback.json (tracked in git); N = monitor index of the output
  camera_feedback.py restore [--open]   setup + apply that file; --open also opens the projector
                                        on the saved display (matched by its size)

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
SAVED = os.path.join(HERE, "..", "obs_config", "camera_feedback.json")
KEYS = {"mode": 0, "converge_px": 0.0, "balance": 0.5, "gain": 1.0,
        "stretch_x": 1.0, "center_x": 0.5}                               # shader defaults


async def call(ws, req, data=None, ok=True):
    r = await ws.call(simpleobsws.Request(req, data or {}))
    if ok and not r.ok():
        raise SystemExit(f"{req}: {r.requestStatus.comment}")
    return r.responseData or {}


async def items(ws):
    r = await call(ws, "GetSceneItemList", {"sceneName": SCENE})
    return {i["sourceName"]: i for i in r["sceneItems"]}


async def reload(ws):
    """Recreate `sbs overlay` with its current settings, so an edited shader file is compiled
    (obs-shaderfilter does not notice the file changing)."""
    f = await call(ws, "GetSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay"})
    st = {k: v for k, v in f["filterSettings"].items() if k not in ("shader_text", "last_error")}
    st.update({"from_file": True, "shader_file_name": os.path.abspath(SHADER)})
    await call(ws, "RemoveSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay"})
    await call(ws, "CreateSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay",
                                          "filterKind": f["filterKind"], "filterSettings": st})
    await call(ws, "SetSourceFilterIndex", {"sourceName": SCENE, "filterName": "sbs overlay",
                                            "filterIndex": f["filterIndex"]})
    await call(ws, "SetSourceFilterEnabled", {"sourceName": SCENE, "filterName": "sbs overlay",
                                              "filterEnabled": f["filterEnabled"]})


async def fill(ws):
    """Stretch the overlay sideways so the camera picture fills the frame's width: measure where
    the picture's left and right edges are with no stretch, then set stretch_x / center_x."""
    import numpy as np, cv2
    async def setf(d):
        await call(ws, "SetSourceFilterSettings", {"sourceName": SCENE, "filterName": "sbs overlay",
                                                   "filterSettings": d, "overlay": True})
    f = await call(ws, "GetSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay"})
    was = {k: f["filterSettings"].get(k, KEYS[k]) for k in ("stretch_x", "center_x")}
    await setf({"stretch_x": 1.0, "center_x": 0.5})
    try:
        cols = None
        for _ in range(4):                      # a few frames: the subject moves
            await asyncio.sleep(0.4)
            r = await call(ws, "GetSourceScreenshot", {"sourceName": SCENE, "imageFormat": "png", "imageWidth": 960})
            img = cv2.imdecode(np.frombuffer(base64.b64decode(r["imageData"].split(",")[1]), np.uint8), cv2.IMREAD_COLOR)
            c = img.max(axis=2).astype(np.float32).mean(axis=0)
            cols = c if cols is None else np.maximum(cols, c)
        lit = np.where(cols > 6.0)[0]
        if len(lit) < 96:
            raise SystemExit("picture too dark to find its edges; nothing changed")
        l, r_ = lit[0] / 960.0, (lit[-1] + 1) / 960.0
    except BaseException:
        await setf(was)
        raise
    print(f"picture spans {100 * l:.1f}% .. {100 * r_:.1f}% of the frame width")
    await setf({"stretch_x": round(1.0 / (r_ - l), 3), "center_x": round((l + r_) / 2, 4)})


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


async def auto(ws):
    """Measure how far apart the two eyes' pictures sit and set converge_px so they coincide.

    Both eyes come from ONE screenshot of the camera input, so a moving subject cannot fool it.
    One shift fits one depth only: things nearer or farther than the main subject stay doubled.
    """
    import numpy as np, cv2
    have = await items(ws)
    cam = next(k for k, s in CAMS.items() if have[s]["sceneItemEnabled"])
    best = []
    for _ in range(3):
        r = await call(ws, "GetSourceScreenshot", {"sourceName": CAMS[cam], "imageFormat": "png", "imageWidth": 960})
        g = cv2.imdecode(np.frombuffer(base64.b64decode(r["imageData"].split(",")[1]), np.uint8), 0).astype(np.float32)
        if have[CAMS[cam]]["sceneItemTransform"]["scaleX"] < 0:
            g = g[::-1, ::-1]                       # the scene shows this camera rotated 180
        w = g.shape[1] // 2
        l, r_ = (cv2.GaussianBlur(x, (0, 0), 1.5) for x in (g[:, :w], g[:, w:2 * w]))
        if max(l.max(), r_.max()) < 30:
            raise SystemExit("picture too dark to measure")
        res = None
        for dy in range(-12, 13):
            for dx in range(-w // 3, w // 3 + 1):   # move the right eye by (dx, dy), compare the overlap
                a_ = l[max(0, dy):l.shape[0] + min(0, dy), max(0, dx):w + min(0, dx)]
                b_ = r_[max(0, -dy):l.shape[0] + min(0, -dy), max(0, -dx):w + min(0, -dx)]
                e = float(np.abs(a_ - b_).mean())
                if res is None or e < res[0]:
                    res = (e, dx / w, dy / l.shape[0])
        best.append(res)
        await asyncio.sleep(0.4)
    fx = sorted(b[1] for b in best)[1]; fy = sorted(b[2] for b in best)[1]
    print(f"{cam}: right eye sits {fx * 100:+.1f}% of the frame width and {fy * 100:+.1f}% of its height from the left eye")
    await call(ws, "SetSourceFilterSettings", {"sourceName": SCENE, "filterName": "sbs overlay",
                                               "filterSettings": {"converge_px": round(480 * fx, 1)}, "overlay": True})


async def save(ws, monitor=None):
    import json
    have = await items(ws)
    st = (await call(ws, "GetSourceFilter", {"sourceName": SCENE, "filterName": "sbs overlay"}))["filterSettings"]
    old = json.load(open(SAVED)) if os.path.exists(SAVED) else {}
    out = {"camera": next((k for k, s in CAMS.items() if have[s]["sceneItemEnabled"]), "stage"),
           "overlay": {k: st.get(k, d) for k, d in KEYS.items()},
           "output_display": old.get("output_display")}
    if monitor is not None:
        m = next(m for m in (await call(ws, "GetMonitorList"))["monitors"] if m["monitorIndex"] == monitor)
        out["output_display"] = {"width": m["monitorWidth"], "height": m["monitorHeight"]}
    json.dump(out, open(SAVED, "w"), indent=1); open(SAVED, "a").write("\n")
    print("saved", os.path.relpath(SAVED), out)


async def restore(ws, open_projector):
    import json
    cfg = json.load(open(SAVED))
    await setup(ws)
    have = await items(ws)
    for k, s in CAMS.items():
        await call(ws, "SetSceneItemEnabled", {"sceneName": SCENE, "sceneItemId": have[s]["sceneItemId"],
                                               "sceneItemEnabled": k == cfg["camera"]})
    await call(ws, "SetSourceFilterSettings", {"sourceName": SCENE, "filterName": "sbs overlay",
                                               "filterSettings": cfg["overlay"], "overlay": True})
    d = cfg.get("output_display")
    if open_projector and d:
        hit = [m for m in (await call(ws, "GetMonitorList"))["monitors"]
               if (m["monitorWidth"], m["monitorHeight"]) == (d["width"], d["height"])]
        if len(hit) == 1:
            await call(ws, "OpenSourceProjector", {"sourceName": SCENE, "monitorIndex": hit[0]["monitorIndex"]})
            print("projector opened on monitor", hit[0]["monitorIndex"])
        else:
            print(f"projector NOT opened: {len(hit)} displays are {d['width']}x{d['height']} (use `monitors` and `open N`)")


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
        elif a[0] == "save":
            await save(ws, int(a[1]) if len(a) > 1 else None)
        elif a[0] == "restore":
            await restore(ws, "--open" in a); await status(ws)
        elif a[0] == "auto":
            await auto(ws); await status(ws)
        elif a[0] == "fill":
            await fill(ws); await status(ws)
        elif a[0] == "reload":
            await reload(ws); await status(ws)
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
