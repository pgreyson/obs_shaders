#!/usr/bin/env python3
"""camera_mask — make and apply a black & white mask image for a camera layer.

The camera filter (camera.shader) can paint over parts of the camera picture before the key:
where the mask image is BLACK the camera pixel is replaced by "Mask level" (default 0 = black),
so the key removes it and the synth shows through 100 %; where it is WHITE the camera is kept.
The mask is in the camera's own frame (the 1920x1080 side-by-side picture the Pi sends), so it
stays on the rig's edges whatever the alignment, convergence or fill zoom are. Any image editor
can paint it; `make` writes a first version that covers the straight vertical and horizontal
bright lines (glass box edges) found in the live picture.

  camera_mask.py make  [stage] [--pad 12] [--feather 4] [--frames 5]   detect lines, write the mask, apply it
  camera_mask.py apply [stage] [--file PATH]                           (re)load a mask you painted
  camera_mask.py off   [stage]

Run with depth_sidecar/.venv/bin/python3 (cv2, numpy). The filter is off for about a quarter
second per frame while `make` reads the raw camera picture.
"""
import argparse, asyncio, base64, os, sys, time
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frame_log as fl

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT = {"stage": "StereoPi stage"}          # where the camera filter sits (see stereo_field.FILTER_AT)
FILTER = "camera"


def mask_path(cam):
    return os.path.join(REPO, "obs_config", "masks", f"{cam}_mask.png")


async def raw_frames(ws, src, n):
    out = []
    for _ in range(n):
        try:
            await fl.call(ws, "SetSourceFilterEnabled", {"sourceName": src, "filterName": FILTER, "filterEnabled": False})
            await asyncio.sleep(0.25)
            r = await fl.call(ws, "GetSourceScreenshot", {"sourceName": src, "imageFormat": "png"})
        finally:
            await fl.call(ws, "SetSourceFilterEnabled", {"sourceName": src, "filterName": FILTER, "filterEnabled": True})
        im = cv2.imdecode(np.frombuffer(base64.b64decode(r["imageData"].split(",")[1]), np.uint8), cv2.IMREAD_COLOR)
        out.append(im.max(2).astype(np.float32) / 255.0)
        await asyncio.sleep(0.6)
    return np.median(np.stack(out), 0)        # median over time: moving highlights drop out


def runs(flags):
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        if not f and start is not None:
            out.append((start, i - 1)); start = None
    return out


def merge(rs, gap=14):
    out = []
    for a, b in rs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def detect(L, ridge=0.02, vfrac=0.30, hfrac=0.25, max_w=50):
    """Straight, thin, long lines only (glass box edges).
    - thin: a pixel counts when it is brighter than its surroundings across the line (ridge);
    - long: a column (row of one eye) is a line when a large share of it is such a ridge;
    - straight and continuous: a vertical line's position must fit one straight line within
      5 px and be present in at least 4 of 6 equal bands of the height; a bright object
      standing on the stage is neither.
    Curved rims cross any one column or row only briefly and are left alone."""
    H, W = L.shape
    Bv = (L - cv2.blur(L, (81, 1))) > ridge
    Bh = (L - cv2.blur(L, (1, 81))) > ridge
    cols = []
    cf = Bv.mean(0)
    for a, b in merge(runs(cf > 0.2)):
        seg = Bv[:, a:b + 1]
        ys = np.where(seg.any(1))[0]
        if len(ys) < 0.3 * H or cf[a:b + 1].max() < vfrac + 0.1 or b - a >= max_w:
            continue
        # straight: the ridge's position down the frame fits one line to within a few px.
        # A glass edge does (1-3 px); a bright object standing on the stage does not (7+ px).
        cx = np.array([np.mean(np.where(seg[y])[0]) for y in ys])
        res = np.std(cx - np.polyval(np.polyfit(ys, cx, 1), ys))
        bands = sum(seg.any(1)[i * H // 6:(i + 1) * H // 6].mean() >= 0.6 for i in range(6))
        if res <= 5.0 and bands >= 4:
            cols.append((a, b))
    rows = []
    for e in (0, 1):
        rf = Bh[:, e * W // 2:(e + 1) * W // 2].mean(1)
        rows += [(e, a, b) for a, b in merge(runs(rf > hfrac)) if b - a < max_w]
    return cols, rows


def build(L, pad, feather):
    H, W = L.shape
    cols, rows = detect(L)
    m = np.full((H, W), 255, np.uint8)
    for a, b in cols:
        m[:, max(0, a - pad):min(W, b + pad + 1)] = 0
    for e, a, b in rows:
        m[max(0, a - pad):min(H, b + pad + 1), e * W // 2:(e + 1) * W // 2] = 0
    if feather > 0:
        k = 2 * int(feather) + 1
        m = cv2.GaussianBlur(m, (k, k), 0)
    return m, cols, rows


async def apply(ws, cam, path, enable=True):
    src = INPUT[cam]
    # obs-shaderfilter reloads the image only when the path changes: blank it first
    await fl.call(ws, "SetSourceFilterSettings", {"sourceName": src, "filterName": FILTER, "filterSettings": {"mask_image": ""}, "overlay": True})
    await asyncio.sleep(0.3)
    await fl.call(ws, "SetSourceFilterSettings", {"sourceName": src, "filterName": FILTER,
                                                  "filterSettings": {"mask_image": path, "mask_enable": enable}, "overlay": True})
    await fl.call(ws, "CreateScene", {"sceneName": "zz_save_nudge"})
    await fl.call(ws, "RemoveScene", {"sceneName": "zz_save_nudge"})


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("make", "apply", "off"))
    ap.add_argument("cam", nargs="?", default="stage", choices=sorted(INPUT))
    ap.add_argument("--pad", type=int, default=12, help="px added each side of a detected line (camera px)")
    ap.add_argument("--feather", type=int, default=4)
    ap.add_argument("--frames", type=int, default=5)
    ap.add_argument("--file")
    a = ap.parse_args()
    ws = await fl.connect()
    path = a.file or mask_path(a.cam)
    try:
        if a.cmd == "off":
            await fl.call(ws, "SetSourceFilterSettings", {"sourceName": INPUT[a.cam], "filterName": FILTER, "filterSettings": {"mask_enable": False}, "overlay": True})
            print("mask off")
        elif a.cmd == "apply":
            await apply(ws, a.cam, path); print("applied", path)
        else:
            L = await raw_frames(ws, INPUT[a.cam], a.frames)
            m, cols, rows = build(L, a.pad, a.feather)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cv2.imwrite(path, m)
            print(f"{a.cam}: frame {L.shape[1]}x{L.shape[0]}; vertical lines at x = {cols}; horizontal at (eye, y0, y1) = {rows}")
            print(f"covered {100 * (m < 128).mean():.1f}% of the frame -> {path}")
            await apply(ws, a.cam, path)
    finally:
        await ws.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
