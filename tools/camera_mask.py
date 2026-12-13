#!/usr/bin/env python3
"""camera_mask — make, pick and apply black & white mask images for a camera layer.

The camera filter (camera.shader) can paint over parts of the camera picture before the key:
where the mask image is BLACK the camera pixel is replaced by "Mask level" (default 0 = black),
so the key removes it and the synth shows through 100 %; where it is WHITE the camera is kept.
A mask is in the camera's own frame (the 1920x1080 side-by-side picture the Pi sends), so it
stays on the rig whatever the alignment, convergence or fill zoom are.

Each camera has a COLLECTION: every PNG in obs_config/masks/<camera>/ is a mask, named by its
file name. Paint your own in any editor and drop them there; the control surface's Mask
selector and `use` pick one.

  camera_mask.py list  [stage]
  camera_mask.py use   [stage] NAME          load that mask (also reloads it after repainting)
  camera_mask.py off   [stage]
  camera_mask.py feather [stage] [NAME] PX   soften that mask's edges by about PX px each way
                                             (NAME defaults to the mask in use; each run adds
                                             to the softness already there)
  camera_mask.py make  [stage] edges         cover the straight bright lines (glass box edges)
  camera_mask.py make  [stage] vortex        keep only the inside of the dish: its rim and
                                             everything outside it are covered  [--inset 30]

Run with depth_sidecar/.venv/bin/python3 (cv2, numpy). `make` reads the raw camera picture:
the filter is off for about a quarter second per frame. Remake after the camera or rig moves.
"""
import argparse, asyncio, base64, os, sys, time
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frame_log as fl

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT = {"stage": "StereoPi stage"}          # where the camera filter sits (see stereo_field.FILTER_AT)
FILTER = "camera"


def mask_dir(cam):
    return os.path.join(REPO, "obs_config", "masks", cam)


def mask_path(cam, name):
    return os.path.join(mask_dir(cam), f"{name}.png")


def collection(cam):
    d = mask_dir(cam)
    return sorted(f[:-4] for f in os.listdir(d) if f.lower().endswith(".png")) if os.path.isdir(d) else []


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


def find_rim(l, rng):
    """The dish rim in one eye: the ellipse whose outline lies on the most bright thin ridges.
    Random 6-point fits (RANSAC), scored by how much of the outline is on a ridge."""
    H, W = l.shape
    ridge = ((l - cv2.blur(l, (41, 41))) > 0.03).astype(np.uint8)
    fat = cv2.dilate(ridge, np.ones((7, 7), np.uint8))
    pts = np.column_stack(np.where(ridge))[:, ::-1].astype(np.float32)
    if len(pts) < 200:
        return None, 0.0
    th = np.linspace(0, 2 * np.pi, 360, endpoint=False)

    def score(el):
        (cx, cy), (d1, d2), ang = el
        t = np.deg2rad(ang)
        x = cx + d1 / 2 * np.cos(th) * np.cos(t) - d2 / 2 * np.sin(th) * np.sin(t)
        y = cy + d1 / 2 * np.cos(th) * np.sin(t) + d2 / 2 * np.sin(th) * np.cos(t)
        ok = (x >= 0) & (x < W) & (y >= 0) & (y < H)
        hit = np.zeros(len(th), bool)
        hit[ok] = fat[y[ok].astype(int), x[ok].astype(int)] > 0
        return hit.mean()

    best, bs = None, 0.0
    for _ in range(1500):
        el = cv2.fitEllipse(pts[rng.choice(len(pts), 6, replace=False)].reshape(-1, 1, 2))
        (cx, cy), (d1, d2), ang = el
        if not (0.2 * W < min(d1, d2) < 0.95 * W and 0.3 * H < max(d1, d2) < 1.3 * H and 0 < cx < W and 0 < cy < H):
            continue
        sc = score(el)
        if sc > bs:
            best, bs = el, sc
    if best is None:
        return None, 0.0
    for _ in range(3):      # refine on the ridge points lying near the outline
        (cx, cy), (d1, d2), ang = best
        t = np.deg2rad(ang)
        d = pts - [cx, cy]
        u = d[:, 0] * np.cos(t) + d[:, 1] * np.sin(t)
        v = -d[:, 0] * np.sin(t) + d[:, 1] * np.cos(t)
        r = np.sqrt((u / (d1 / 2)) ** 2 + (v / (d2 / 2)) ** 2)
        inl = np.abs(r - 1) < 0.03
        if inl.sum() < 60:
            break
        el = cv2.fitEllipse(pts[inl].reshape(-1, 1, 2))
        if score(el) >= bs:
            best, bs = el, score(el)
    return best, bs


def build_vortex(L, inset, feather, edges=None):
    """White inside the dish rim (pulled in by `inset` px so the rim itself is covered), black
    everywhere else. `edges`: an existing edges mask, used only to ignore the box edges while
    looking for the rim."""
    H, W = L.shape
    m = np.zeros((H, W), np.uint8)
    rng = np.random.default_rng(1)
    found = []
    for e in (0, 1):
        x0 = e * W // 2
        l = L[:, x0:x0 + W // 2].copy()
        if edges is not None and edges.shape == L.shape:
            l[edges[:, x0:x0 + W // 2] < 250] = 0
        el, sc = find_rim(l, rng)
        found.append((el, sc))
        if el is None:
            continue
        (cx, cy), (d1, d2), ang = el
        half = np.zeros((H, W // 2), np.uint8)
        cv2.ellipse(half, ((cx, cy), (max(d1 - 2 * inset, 4), max(d2 - 2 * inset, 4)), ang), 255, -1)
        m[:, x0:x0 + W // 2] = half
    if feather > 0:
        k = 2 * int(feather) + 1
        m = cv2.GaussianBlur(m, (k, k), 0)
    return m, found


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
    ap.add_argument("cmd", choices=("list", "use", "off", "make", "feather"))
    ap.add_argument("args", nargs="*", help="[camera] [mask name]")
    ap.add_argument("--pad", type=int, default=12, help="edges: px added each side of a line (camera px)")
    ap.add_argument("--inset", type=int, default=30, help="vortex: px the kept area is pulled inside the rim")
    ap.add_argument("--feather", type=int, default=4)
    ap.add_argument("--frames", type=int, default=5)
    ap.add_argument("--no-apply", action="store_true", help="make: write the file but do not switch to it")
    a = ap.parse_args()
    rest = list(a.args)
    cam = rest.pop(0) if rest and rest[0] in INPUT else "stage"
    name = rest[0] if rest else None
    if a.cmd == "list":
        print(cam, "masks:", ", ".join(collection(cam)) or "(none)", "  in", mask_dir(cam)); return
    ws = await fl.connect()
    try:
        if a.cmd == "off":
            await fl.call(ws, "SetSourceFilterSettings", {"sourceName": INPUT[cam], "filterName": FILTER, "filterSettings": {"mask_enable": False}, "overlay": True})
            print("mask off")
        elif a.cmd == "feather":
            px = float(rest.pop()) if rest and rest[-1].replace(".", "", 1).isdigit() else 30.0
            name = rest[0] if rest else None
            if name is None:
                st = (await fl.call(ws, "GetSourceFilter", {"sourceName": INPUT[cam], "filterName": FILTER}))["filterSettings"]
                name = os.path.splitext(os.path.basename(st.get("mask_image") or ""))[0]
            if name not in collection(cam):
                sys.exit(f"no mask '{name}' for {cam}; have: {', '.join(collection(cam))}")
            path = mask_path(cam, name)
            m = cv2.imread(path, 0)
            w = m.shape[1] // 2
            # each eye on its own, so one eye's mask never bleeds across the seam
            m = np.hstack([cv2.GaussianBlur(h, (0, 0), px / 2.5, borderType=cv2.BORDER_REPLICATE) for h in (m[:, :w], m[:, w:])])
            cv2.imwrite(path, m)
            print(f"{name}: edges softened by ~{px:g} px; fully kept {100 * (m > 250).mean():.1f}%, partly {100 * ((m > 4) & (m <= 250)).mean():.1f}% of the frame")
            await apply(ws, cam, path)
        elif a.cmd == "use":
            if name not in collection(cam):
                sys.exit(f"no mask '{name}' for {cam}; have: {', '.join(collection(cam))}")
            await apply(ws, cam, mask_path(cam, name)); print("using", name)
        else:
            if name not in ("edges", "vortex"):
                sys.exit("make what? edges or vortex")
            L = await raw_frames(ws, INPUT[cam], a.frames)
            os.makedirs(mask_dir(cam), exist_ok=True)
            path = mask_path(cam, name)
            if name == "edges":
                m, cols, rows = build(L, a.pad, a.feather)
                print(f"{cam}: vertical lines at x = {cols}; horizontal at (eye, y0, y1) = {rows}")
            else:
                ep = mask_path(cam, "edges")
                m, found = build_vortex(L, a.inset, a.feather, cv2.imread(ep, 0) if os.path.exists(ep) else None)
                for e, (el, sc) in enumerate(found):
                    print(f"{cam} eye {e}: " + (f"rim centre ({el[0][0]:.0f},{el[0][1]:.0f}) axes {el[1][0]:.0f} x {el[1][1]:.0f}, {100 * sc:.0f}% of the outline on the rim" if el else "rim NOT found"))
                if any(el is None or sc < 0.6 for el, sc in found):
                    sys.exit("rim not found reliably in both eyes; nothing written")
            cv2.imwrite(path, m)
            print(f"kept {100 * (m > 128).mean():.1f}% of the frame -> {path}")
            if not a.no_apply:
                await apply(ws, cam, path)
    finally:
        await ws.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
