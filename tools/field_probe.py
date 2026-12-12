#!/usr/bin/env python3
"""field_probe — where the CAMERA layers sit in depth, for the control surface's depth scope.

The splat plugin reports the synth's depth itself (it manufactures it). A camera's depth is
real, so it has to be measured: every PERIOD_S this matches features between the two eyes of
each ENABLED camera scene (the stereo_field.py probe: displayed disparity, canvas px, + in
front of the screen) and writes /tmp/stereo_field_layers.json:

  {"t": epoch, "synth_scale": 0.8,
   "layers": {"stage": {"p5":…, "p50":…, "p95":…, "dy":…, "n":…, "t": epoch}, …}}

synth_scale = the `pillar box` filter's horizontal squeeze of the synth (it scales the
synth's disparity by the same factor, after the splat). A layer that cannot be measured
(too few matches) keeps its last reading with its old timestamp; the page greys it out.

Run detached (see launch_dual.sh), with the venv that has OpenCV:
  nohup depth_sidecar/.venv/bin/python3 tools/field_probe.py > /tmp/field_probe.log 2>&1 &
"""
import asyncio, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stereo_field as sf  # noqa: E402

PERIOD_S = 20.0
OUT = "/tmp/stereo_field_layers.json"


SCALE = 2   # measure at 1/SCALE of the canvas: a quarter of the readback, encode and SIFT cost


async def shot(o, name):
    r = await o.call("GetSourceScreenshot", {"sourceName": name, "imageFormat": "png",
                                             "imageWidth": 3840 // SCALE, "imageHeight": 1080 // SCALE})
    buf = sf.np.frombuffer(sf.base64.b64decode(r["imageData"].split(",", 1)[1]), sf.np.uint8)
    return sf.cv2.imdecode(buf, sf.cv2.IMREAD_UNCHANGED)


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


async def once(o, state):
    items = {i["sourceName"]: i["sceneItemEnabled"]
             for i in (await o.call("GetSceneItemList", {"sceneName": "Scene"}))["sceneItems"]}
    scale = 1.0
    try:
        r = await o.call("GetSourceFilter", {"sourceName": sf.SYNTH, "filterName": "pillar box"})
        if r.get("filterEnabled"):
            scale = float(r["filterSettings"].get("aspect_correction", 1.0))
    except Exception:
        pass
    for cam in sf.CAMERAS:
        if not items.get(cam):
            state["layers"].pop(cam, None)
            continue
        t0 = time.time()
        m = await asyncio.get_event_loop().run_in_executor(None, sf.measure, await shot(o, cam))
        if m:
            state["layers"][cam] = {k: round(m[k] * SCALE, 1) for k in ("p5", "p50", "p95", "dy")}
            state["layers"][cam].update(n=m["n"], t=round(time.time(), 1))
        state["cost_s"] = round(time.time() - t0, 2)
    state.update(t=round(time.time(), 1), synth_scale=scale)
    with open(OUT + ".tmp", "w") as f:
        json.dump(state, f)
    os.replace(OUT + ".tmp", OUT)


async def shift_of(o, cam):
    """The camera filter's own contribution to displayed disparity (px): convergence plus the
    difference of the per-eye trims. Moving it shifts the whole camera picture 1:1."""
    st = await o.filt(sf.FILTER_AT[cam], sf.ALIGN)
    return float(st.get("convergence", 0.0)) + float(st.get("left_x", 0.0)) - float(st.get("right_x", 0.0))


EYE_W = 1920.0


async def frame_lock(o):
    """Keep every camera's window on the synth's frame, so the camera layer fills exactly the
    area the synth fills (the camera shader enlarges its picture to fill whatever window it is
    given). The synth frame follows from its own settings: the pillar box squeezes the picture
    to aspect*1920 px per eye, and the splat's floating window trims one side of each eye by
    the frame's disparity, aspect*Plane. Runs twice a second; writes only when something moved."""
    try:
        sp = await o.filt(sf.SYNTH, "stereo splat")
        r = await o.call("GetSourceFilter", {"sourceName": sf.SYNTH, "filterName": "pillar box"})
        a = float(r["filterSettings"].get("aspect_correction", 0.75)) if r.get("filterEnabled") else 1.0
        depth = a * float(sp.get("plane_px", 0.0)) if sp.get("window") else 0.0
        want = {"window_width": round(a * EYE_W - abs(depth), 1), "window_offset": round(depth, 1), "window_shift": 0.0}
        for cam in sf.CAMERAS:
            st = await o.filt(sf.FILTER_AT[cam], sf.ALIGN)
            if any(abs(float(st.get(k, 0.0)) - v) > 0.75 for k, v in want.items()):
                await o.setf(sf.FILTER_AT[cam], sf.ALIGN, want)
                log("frame lock:", cam, want)
    except Exception as e:
        log("frame lock skipped:", repr(e)[:100])


async def main():
    state = {"layers": {}}
    n = 0
    while True:
        try:
            async with sf.OBS() as o:
                shifts = {}
                while True:
                    t0 = time.time()
                    await once(o, state)
                    for cam in state["layers"]:
                        shifts[cam] = await shift_of(o, cam)
                    if n % 15 == 0:
                        log({k: (v.get("p50"), v.get("n")) for k, v in state["layers"].items()},
                            "cost", state.get("cost_s"), "s")
                    n += 1
                    # between measurements, follow the Convergence slider at once: a change of
                    # the filter's shift moves the last reading by exactly that much
                    while time.time() - t0 < PERIOD_S:
                        await asyncio.sleep(0.5)
                        await frame_lock(o)
                        moved = False
                        for cam, L in state["layers"].items():
                            now = await shift_of(o, cam)
                            d = now - shifts.get(cam, now)
                            if abs(d) > 0.05:
                                for k in ("p5", "p50", "p95"):
                                    L[k] = round(L[k] + d, 1)
                                shifts[cam] = now
                                moved = True
                        if moved:
                            state["t"] = round(time.time(), 1)
                            with open(OUT + ".tmp", "w") as f:
                                json.dump(state, f)
                            os.replace(OUT + ".tmp", OUT)
        except Exception as e:
            log("error:", repr(e), "- retrying in 15 s")
            await asyncio.sleep(15)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
