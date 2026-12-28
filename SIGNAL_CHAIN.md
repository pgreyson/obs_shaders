# Signal chain — status as of 2026-11-07 (camera feedback path added 2026-12-20)

Source-to-screen map of the live rig. Kept current by hand; when something here
changes, change it here too. Config snapshots live in [`obs_config/`](obs_config/),
launch in [`launch_dual.sh`](launch_dual.sh) (+ [`launch_stereopi.sh`](launch_stereopi.sh)).

```
video synth ──HDMI──► Elgato 4K S ──┐                     OWL-ACDC ◄── rack CV (4 ch)
                                    │                         │  control_bridge (60 Hz)
StereoPi (stereo lens) ─HDMI─► Blackmagic UltraStudio ─┐      ▼
                                    │                  │   shader params
                                    ▼                  ▼
                     MAIN  elegato->full_sbs  (3840×1080, ws :4455, the only shaders)
                       Scene = synth layer (Elgato + chain)  ⊕  camera_chain (screen/keyed)
                                    │ program ─► OBS Virtual Camera
                                    │ scene camera_feedback (both camera eyes merged, mono) ─► projector on
                                    │   the Mac's HDMI out ─► composite converter ─► Edirol V4 ─► video synth
                                    │ Mic/Aux ─► monitor → VITURE glasses (+15 dB, limiter)
          ┌─────────────────────────┼──────────────────────────┐
          ▼                         ▼                          ▼
 full_sbs->twitch (:4456)   full_sbs->youtube (:4457)   full_sbs->projector (:4458)
 letterbox, VT h264 6000    letterbox, VT h264 8000     half-SBS squash, no stream
 → Twitch                   → YouTube RTMPS (custom)    → fullscreen projector on LTV
 Mic/Aux → stream           Mic/Aux → stream            Mic/Aux → monitor → LTV HDMI audio
```

## Inputs

| input | path | notes |
|---|---|---|
| Video synth | HDMI → **Elgato 4K S** (picture + audio) | Every instance's `Mic/Aux` captures the Elgato's CoreAudio device directly (UID-pinned, never "default"). CoreAudio allows all four readers at once. |
| Stereo cameras ×2 | Two StereoPi + stereo lens, 1920×1080 SBS (960/eye) → HDMI → two **Blackmagic UltraStudio Recorder 3G** boxes on the OWC Thunderbolt hub: **stage** = avcapture id `94:14e3c000:…` (hub route 701), **room** = `94:7892aa70:…` (route 501). macOS names both identically; only the id differs. Each box feeds **one** OBS instance at a time (`tools/bmd_handoff.py` moves the stage box). Several minutes from Pi power-on to first frames. The stereo lens puts the raw eyes ~140 source px apart horizontally and ~49 px vertically; that offset scales with zoom. UltraStudio needs a real Thunderbolt cable — a USB-C charge cable leaves it invisible. |
| CV | rack → **OWL-ACDC** USB (4 DC-coupled inputs, ±5 V ↔ ±1.0) → `control_bridge/bridge.py` | ch0 splat depth (wrapped by camera alignment), ch1 bake hue rotation, ch2 palette rotation, ch3 palette hue pull. The video-rack crow (`sieve_dual`) is the usual CV source. |

## Main instance — `elegato->full_sbs` (ws :4455, canvas 3840×1080)

> **Pass merge, 2026-11-18 (supersedes the filter lists below where they differ).** Main was at
> 45 ms a frame (22 fps). Measured by switching each filter off: EVERY shader pass on the
> 3840×1080 canvas costs 2–4 ms whatever it computes, so passes were merged, controls unchanged:
> - each camera scene: `sbs align` + `camera key` + `camera out` → ONE filter **`camera`**
>   ([`camera.shader`](camera.shader); `key_enable` replaces switching the key filter off).
>   `tools/camera_chain.py merge | drop-old | reload`.
> - synth: `synth color` + `palette` → ONE filter **`synth color`**
>   ([`synth_color_palette.shader`](synth_color_palette.shader)); the bridge's palette knobs now
>   target filter `synth color`. `tools/synth_merge.py merge | drop-old | reload`.
> - `display zero` is OFF and at 0: its offset (93 px) is FOLDED into the splat plane, both camera
>   convergences and both camera window offsets. The running total is
>   `control_surface/.display_zero.json`; move it with the surface's "global zero" or
>   `tools/stereo_field.py zero N` (both shift all five values together).
> - the projector relay is stopped while no projector is attached (−4 ms on main; start it with
>   `tools/relaunch_projector.sh`).
> Result: 45 → ~34 ms (29–30 fps). The old filters are still present, DISABLED, for rollback
> (dumps in `obs_config/*_before_2026-11-18.json`) until `drop-old` is run. Next lever if more
> margin is needed: `field smooth h` + `v` (6 ms) into the splat plugin.

The only instance that runs shaders. Streams nowhere; its program feeds the OBS
Virtual Camera for the relays. Scene `Scene`, bottom to top:

1. **Synth layer** — source `Video Capture Device` (Elgato), stretched to 3840×1080.
   Chain: `test pattern`[off] → `sbs align`[off] → `synth color` → `palette` →
   `depth bake` → `field smooth h` → `field smooth v` → `stereo splat` (native
   plugin) → `stereo soften`[off] → `stereo displace`[off] → `pillar box`[off].
   Output: full-SBS stereo, one eye per 1920 px half. The 4:3 synth is STRETCHED to the
   16:9 eye (2026-11-08, user's choice: the cameras are 16:9 and pillar boxing wasted the
   projector's width); `pillar box` sits at aspect 1.0 and disabled — a passthrough pass
   costs ~4 ms of the 33 ms frame budget, so unused filters stay OFF, not neutral.
2. **Camera layers** — nested scenes **`stage`** (raw `StereoPi stage`) and
   **`room`** (raw `StereoPi room`), each with the camera stretched to
   3840×1080 inside it; room sits below stage in `Scene`. Each scene carries the same
   filter set (room's sbs align is auto-measured with SIFT on the raw pair — re-run after any refocus, it moved the vertical by 23 px: currently left_y +76.7 / right_y −76.7, left_x −75.7 / right_x +75.7, per-edge masks user-trimmed; `camera key` is OFF on room — a lit room has no black background to key). The room rig is
   mounted upside down: its item inside `room` is scaled −1/−1 (a 180° turn of the
   whole SBS frame, which rights each eye AND swaps the eye halves — a vertical flip
   alone would leave it mirrored with the eyes crossed). Scene filters (rationalised
   2026-11-14 — split by WHAT A CONTROL AFFECTS, `tools/camera_chain.py status`; the old
   six-filter chain `sbs align → synth color → palette → pillar box → mix opacity → camera key`
   is kept verbatim in `obs_config/camera_chain_before_2026-11-14.json` for rollback):
   1. **`sbs align`** ([`sbs_align.shader`](sbs_align.shader)) — alignment CORRECTNESS only:
      per-eye x/y shift (**canvas px = 2× camera px**, slider ±400) and **`mask_common`**: after
      the shift each eye is cropped, hard, to the region BOTH eyes can see, so no pixel is
      visible to one eye only.
   2. **`camera key`** ([`camera_key.shader`](camera_key.shader)) — the KEY and nothing else.
      `key_source` picks luma / chroma / max; `key_gain` / `key_gamma` / `key_contrast` /
      `key_brightness` condition a private copy of the pixel that only the key measures (boost a
      dark source to get a hard key — the colour leaving the filter is untouched); `luma_min`
      threshold / `luma_smooth` ramp; morphological hole fill (a keyed-out pixel is kept when
      foreground is found within `fill_radius` px in ≥ `fill_cover` of 16 directions, rays never
      cross the eye seam); `key_amount` 0 = plain unkeyed mix (or just disable the filter).
   3. **`camera out`** ([`camera_out.shader`](camera_out.shader)) — everything about the LOOK,
      natural units (1.0 / 0 = neutral, exact passthrough at defaults): the stereo WINDOW
      (`window_width` same in both eyes, `window_shift` both together, `window_offset` = left
      window minus right — floating-window depth, + = in front of the screen — `mask_top` /
      `mask_bottom`, and `vignette` px of feather to TRANSPARENT so a narrower field of view
      blends into the layer beneath; moved here from sbs align), then soften → black level →
      gain → contrast → gamma → brightness → saturation → hue shift (°) → hue concentration
      (`hue_peaks` / `hue_pull` / `hue_phase`, the hue-only part of palette_quantize) → `opacity`.
      Alpha from the key is only ever multiplied here, so nothing in this stage can change
      what was keyed. `bypass` (checkbox) passes the key's output straight through — window,
      grading and opacity all off — to see what the stage is being fed. Room currently: width 1161, shift −10, offset +28, vignette 184, opacity 0.06.
   Three passes instead of five: render time on main fell 54.5 → 41 ms (17.8 → 24 fps) at the
   migration. NOTE: filter add/remove over obs-websocket does not mark the project changed, so
   OBS does not autosave such a change — `camera_chain.py` creates and removes a scratch scene
   afterwards, which does trigger the save (check the collection file's mtime if in doubt). Blend **normal**, so the keyed statue occludes the synth. Depth synthesis is
   off here: the camera already carries real stereo. **Trim sbs align / camera out on
   `stage` / `room`, not on the inputs**, so the raw inputs stay unfiltered.

**Stereo field: one scale for all three layers (2026-11-14).** Unit everywhere: displayed
disparity = x_left − x_right in CANVAS px (1920 per eye), **+ = in front of the screen, − = behind**.
- **Synth** (`stereo splat` plugin): disparity of bake depth dt (1 = near) is
  `plane_px + thickness_px · (dt − anchor)`. `thickness_px` = total depth range, linear, driven by CV
  ch0 (bridge `out_range` 0…80 px; above ~80 the eyes differ too much to fuse, tried 160 on 2026-11-15); `plane_px` = where the anchor depth sits;
  `anchor` = what holds still when thickness moves (1 front, 0.5 middle, 0 back);
  `frame_inset_px` = fixed crop margin per side, so the picture no longer zooms with the depth knob.
  `vignette_pct` (2026-11-15) = DEPTH VIGNETTE: depth relative to the anchor ramps (smoothstep) from 0 at
  all four frame edges to full once that % of the frame inward, so the edges sit flat at `plane_px` and
  the centre can carry more thickness; 0 = off. Slider ranges: plane ±300, thickness 0…600.
  COMFORT ZERO IS NOT 0 PX in the Viture glasses: Paul finds anything below about +35 px painful at any
  thickness, and runs synth and cameras at roughly +70…+170. Treat ~+35 as the far limit, not 0.
  DISPLAY ZERO (2026-11-15): `display zero` (`display_zero.shader`) on main's PROGRAM scene `Scene` adds
  `zero_px` to the displayed disparity of every layer at once (left eye right by zero/2, right eye left
  by zero/2) and is baked into vcam, so Twitch/YouTube/projector carry it; Viture is the reference.
  With it set to the glasses' relaxed value, 0 on plane/convergence/window means the relaxed plane.
  `tools/stereo_field.py zero [N] [--keep]` reads/sets it; `--keep` subtracts the change from the splat
  plane and both camera convergences so the picture does not move. `status` measures the layer scenes,
  i.e. BEFORE this offset.
  `tools/relaunch_main.sh` restarts main alone (relays keep their streams) to load a rebuilt plugin.
  These replace `depth` (squared budget) + `convergence` (in units of that budget), which moved both
  planes at once; an old scene is migrated to the identical picture on first load. The bridge writes
  thickness only: the `CameraAlign` solver, its offset files and `tools/synth_plane.py` are gone.
- **Cameras** (`sbs align`): one `convergence` slider (+ = toward viewer) on top of the per-eye trims.
- **`tools/stereo_field.py`** (run with `depth_sidecar/.venv/bin/python3`, needs OpenCV): `status`
  measures every layer by feature matching between the eyes and prints them on one strip with the
  program total against a budget (default 58 px = 3 % of the eye width); `converge stage|room|both
  [--at 0] [--pct 50] [--fix-vertical]` puts a camera subject on the screen plane and removes vertical
  offset; `snap [--to stage] [--gap 6] [--side behind|front]` parks the synth just behind (or in front
  of) the camera subject; `set plane|thickness|anchor V`. On demand only: re-run converge/snap after
  re-zooming or moving a camera.
- Measured before (same day): stage +58…+85, room +74…+109, synth −84…+77 → 10 % of the eye width,
  layers in different places, 7–11 px vertical error on the cameras. After `converge both
  --fix-vertical`: stage −7…+19, room −22…+12, vertical < 1.5 px.

Audio: `Mic/Aux` unmuted, *monitor and output*, monitoring device = system default
(VITURE DisplayPort audio) via filters `Monitor Gain` +15 dB → `Monitor Limiter` −3 dB
(the VITURE has no macOS volume control and the fader tops out at 0 dB).

### Live control
- `control_bridge` writes CV → filter properties every pass. Knobs are relative to the touch surface (2026-11-18): a value set on the surface becomes the meaning of the knob's current position (`remap(cv) + offset`, clamped to the mapping's `limits`); offsets persist in `control_bridge/.cv_offsets.json`, cleared from the surface. Launch detached with
  nohup and **its `.venv` python** (system python lacks numpy).
- Room depth (draping the synth over a measured depth map of the room: `depth_sidecar`,
  the `StereoPi Depth` Syphon source and `depth bake`'s `room_*` controls) was shelved on
  2026-11-22 and pulled out of the live chain; everything needed to bring it back is in
  [`archive/room_depth/`](archive/room_depth/README.md).
- `tools/sbs_mode.py on|off` switches main's synth chain for SBS *input* (camera on the
  Elgato) — not used in the current topology; harmless.

### Common stereo window (program-wide) — currently OFF
`Scene` itself carries one last filter, **`stereo window`** (disabled 2026-11-08: with the synth
full-width and every camera layer masking its own eyes identically, the program-wide window only
narrowed the frame and cost a render pass; re-enable it with `tools/stereo_window.py set …` if a
floating window for the whole program is wanted again) ([`stereo_window.shader`](stereo_window.shader)):
the same model as the layers: `window_width` (identical in both eyes), `window_shift`,
`window_offset` (floating-window depth), `margin_top`, `margin_bottom`. `tools/stereo_window.py
auto` intersects the ENABLED layers' per-eye windows (synth pillar box, each camera layer's
shift mask from `sbs align` ∩ its own window from `camera out`), equalises the two eye widths around their centres and writes
width/shift/offset and leaves `margin_top`/`margin_bottom` at 0 (each camera layer
already masks both eyes to one vertical span, so a program-wide top/bottom crop only costs height;
`auto --vertical` crops anyway); `set WIDTH SHIFT OFFSET TOP BOTTOM` forces values. Re-run `auto` after
toggling layers or re-trimming a layer.

## Relays (each 1920×1080, source = main's virtual camera, **no shaders**)

| instance | ws | program | output | audio |
|---|---|---|---|---|
| `full_sbs->twitch` (dir `structure-elegato-projector-halfsbs`, collection file `structure-elegato-stereo.json`) | 4456 | `full_sbs` letterbox | Twitch, VideoToolbox h264 CBR 6000, keyint 2 | Mic/Aux unmuted → stream |
| `full_sbs->youtube` | 4457 | `full_sbs` letterbox | YouTube RTMPS (**`rtmp_custom`**, never the built-in YouTube service — CEF dock crashes a 3rd instance), VideoToolbox CBR 8000 | Mic/Aux unmuted → stream |
| `full_sbs->projector` | 4458 | `half_sbs` squash | fullscreen Program projector on the **LTV** display (`projector/projector.py open`) | Mic/Aux unmuted, monitor-only → LTV HDMI audio |

Both relays also carry a `half_sbs` scene as the format switch. The legacy Elgato
source + shader chain was removed from the relays on 2026-11-07: it held ~2 GB per
relay and pushed the 8 GB M2 into swap.

## Daemons (all detached with nohup — Claude Code background tasks die at session end)

| daemon | launch | log |
|---|---|---|
| control bridge | `control_bridge/.venv/bin/python3 control_bridge/bridge.py` | `/tmp/owl_bridge.log` (`camera_align:` lines) |
| YouTube watchdog | `youtube_live/.venv/bin/python3 youtube_live/yt_live.py watch` | `/tmp/yt_live.log` |
| touch control surface (iPad, `http://<mac>:8080/`) | `control_bridge/.venv/bin/python3 control_surface/server.py` (started by `launch_dual.sh`) | `/tmp/control_surface.log` |

## Dormant

- `stereopi->full_sbs` (ws :4459, `launch_stereopi.sh`): the camera alone through the
  chain. Stopped — starting it steals the Blackmagic from main.
- In main: scene `camera_test`, the `Oracle Preview` and `Test Pattern` layers (off).

## Stream picture: gap between the eyes (Cardboard viewers)

A phone in a Cardboard-type viewer has a divider between the lenses, so in the STREAMED picture
the two eyes must not meet. `tools/stream_gap.py <percent>` shrinks each eye in the Twitch and
YouTube relays' `full_sbs` scene, keeping its 16:9 shape and its centre (the quarter points of
the frame), which leaves black between the eyes (the given % of the stream width), half of
that at each outer edge, and above/below. It is two cropped scene items of the virtual-camera
input, no shader. Main, the Viture and the phone viewer page are not affected. It also draws a hairline round each eye, as on a stereo card: one transparent frame picture
(`obs_config/eye_frames/`, regenerated when needed; source `Eye frames`, one scene item per eye;
`LINE_PX` / `LINE_GREY` / `MARGIN_PX` in the tool). The frames are larger than the eye pictures and
sit at the screen plane unless `--frame-depth <px>` is given; they do not follow global zero
(tried and dropped the same day). `0` restores
the plain picture, `show` prints the state. Set to 3 % on 2026-11-21: on a phone that is a little wider than the viewer page's two alignment lines (17 pt apart).

## Frame budget: the rig is GPU-bound

Profiled 2026-11-21 (`sample` on main, `ioreg -c IOAccelerator` for utilisation): main's render
thread spends ~70 % of every frame waiting for the GPU (`gs_stagesurface_map` →
`MTLCommandBuffer waitUntilCompleted`, once for the output frame and once in the splat), and the
GPU sits at 82–88 % for the whole machine. So frame time follows TOTAL GPU load, from every OBS
instance. Toggling a filter while main is over 33 ms overstates its cost several times (frames
spill); measure under budget, alternating A/B, medians.

- The biggest single load was the splat's per-pixel warp mesh: 8.3 M vertices a frame for both
  eyes. `mesh_step` (plugin, warp mode) draws a connected mesh with a vertex every N px, colour
  still per pixel: at 4, main went 30 → 26.7 ms and GPU 86 → 82 %, with synth + both cameras on
  and all OBS windows open (0 skipped frames). Pictures at 1/2/4 match on the test image.
- Field smoothing moved into the plugin (`smooth_sigma`, same kernel, same picture to ±3/255);
  the two `field smooth` filters stay off. That did NOT save time (29.7 vs 29.1 ms).
- Open OBS windows (previews) and the relays add GPU load; near the limit minimising windows
  (`tools/obs_windows.sh minimize|restore`) recovered several ms, but it is no longer needed.
- Under budget, each camera layer costs about 3.5 ms, the synth layer about 12.

## Known failure: scrambled camera pictures after a power loss

After the Mac and the Pis lost power together (2026-11-21), both UltraStudio boxes locked to
the Pis' HDMI wrongly: the raw camera frames were wrapped sideways and vertically with the
blanking visible inside the picture, and the stage box reported 1280×720 instead of 1920×1080.
Releasing and reselecting the devices in OBS did not help. Rebooting each Pi did
(`tools/pi_conf.sh <ip> run reboot`): the HDMI signal drops and the box locks again.

## Known failure: fullscreen projectors on a display that goes away

If a display carrying a fullscreen projector (VITURE, LTV) is turned off or unplugged,
the OBS instance owning that projector logs `obs_display_init: Failed to create swap
chain` repeatedly and **leaks memory without bound** (2026-11-08: the projector
instance reached 19 GB, swap 21 GB, and main could no longer create GL surfaces —
the Filters dialog preview went blank). Fix: restart that instance
(`projector/projector.py` relaunch or `launch_dual.sh`); swap drains immediately.

**YouTube relay SIGSEGVs ~6 s after the RTMP connection succeeds:** its service was switched to the built-in
`YouTube - RTMPS` (`rtmp_common`) — on 2026-11-13 by `yt_live.py`'s stream-key push. That service makes the
frontend open its YouTube dock on stream start (needs CEF → crash in a `--multi` relay). The relay must stay
`rtmp_custom` (server `rtmps://a.rtmps.youtube.com:443/live2` + key); `yt_live.py` now preserves that type.
After a crash macOS may reopen the app WITHOUT its `--multi …` arguments — look for an argument-less `OBS YouTube`
process and kill it before relaunching properly.

**Camera sources frozen in main while the Pis answer ping/HTTP:** VideoCore firmware mailbox wedge (both Pis on
2026-11-13, room alone on 11-09): on the Pi console `vcgencmd measure_temp` prints nothing and `dmesg -T` shows
hourly `mbox_send_message returned -62`. `?command=reboot` on each affected Pi; frames resume in OBS by themselves.
**Automatic recovery (2026-11-14): `tools/pi_watchdog.py`** (started by `launch_dual.sh`, log
`/tmp/pi_watchdog.log`) hashes a small screenshot of `StereoPi stage` / `StereoPi room` every 5 s;
a frame unchanged for 30 s is checked on the Pi itself (console: `vcgencmd measure_temp` empty, or
raspivid's `/proc/<pid>/stat` CPU ticks unchanged over 4 s) and only a confirmed stall gets
`?command=reboot`, then a 4 min cooldown. A Pi whose console does not answer is logged once as
needing a power cycle. The log doubles as the freeze-frequency record for the config experiment below.
**Prime suspect found 2026-11-14 ~13:00: Cosmostreamer's TFT mirror daemon.** The two Pis' configs
are byte-identical (config.txt, cmdline, cosmostreamer.conf, stereopi.conf, rtsp.conf, firmware) — the
CPU difference was `./tft-display-waveshare20` (conf `tft_display_enabled=1`, `tft_display_model=1` =
Waveshare 2" SPI screen, which neither Pi has): 37 % CPU on stage, 88 % on room, 7 threads, holding
`/dev/vcio` (the firmware MAILBOX), `/dev/vchiq` (dispmanx) and `/dev/mem` open — i.e. a userspace
process hammering the exact interface that wedges, forever, for a display that isn't there. Disabled
with `tools/pi_conf.sh <ip> tft-off` (+ reboot): stage done 13:52 (daemon gone, raspivid CPU halved);
room pending — it was unreachable again (see below). `./rc --enabled=0` (pigpio, ~25 % CPU) also runs
with nothing to do but has no conf switch; left alone.
**Room Pi second failure mode (2026-11-14 ~13:30, 2 h after a power cycle):** no ping, no console,
yet its HDMI picture kept MOVING in OBS — the VideoCore was fine and the ARM/Linux side (or its WiFi)
died. Different from the mailbox wedge; only a power cycle recovers it. The watchdog logs it as
"console unreachable" in its 10-min health line and cannot act.
**Config experiment (2026-11-14 11:28, stage Pi only; room is the control):** `/boot/config.txt`
`[all]` now has `gpu_mem=256` (was 160 — Pi engineers traced one firmware-timeout family to GPU memory
exhaustion), `force_turbo=1` + `arm_freq=1200` (fixed clock: the `ondemand` governor's clock requests
are the first callers to time out when the firmware wedges; 1200 instead of 1500 to hold the heat —
71 °C right after boot). Original kept at `/boot/config.txt.bak-20261114` on the Pi. Compare the two
Pis' reboot counts in `/tmp/pi_watchdog.log` over the next days. Console recipe: `mount -o remount,rw
/boot`, `sed -i` with UNANCHORED patterns (the console escapes `^ $ [ ]` and swallows `>`), `sync`,
`mount -o remount,ro /boot`, `reboot`; check with `vcgencmd get_config int`.
Variant (stage, 11-13 evening, 5 h uptime): `measure_temp` answered and dmesg was clean, yet the feed was frozen —
raspivid itself had stalled: `cat /proc/<raspivid pid>/stat` fields 14/15 (utime/stime) did not change over 5 s at a
nominal 30 fps, and cosmostreamer-ng was idle. Same fix (reboot, back in ~15–50 s). So the decisive test is raspivid's
CPU ticks, not the mailbox; `measure_temp` empty is sufficient but not necessary.

**Relays show a frozen Virtual Camera after main was relaunched with a different OBS build:** the camera system
extension got replaced and the relays' capture sessions stayed on the dead one — relaunch the relays.

**No audio anywhere, meters dead in every instance (2026-11-10, 2026-11-12):** the Elgato's
CoreAudio capture stalls inside OBS with nothing in the log — CoreAudio shows no process has the
Elgato open while a recording from any other process works. Fix: re-apply the same `device_id` to
`Mic/Aux` with `SetInputSettings` (the source closes and re-opens the device, ~18 s). Never bounce it
through `default` (= OWL → CV noise on the streams). `tools/audio_watchdog.py` (started by
`launch_dual.sh`, log `/tmp/audio_watchdog.log`) watches `InputVolumeMeters` on all four instances
and does this automatically after 30 s without levels. If the re-init itself hangs, look for a macOS
microphone-permission dialog — each renamed OBS bundle is its own identity to the privacy system.

**Projector silent although meters move:** the instance started while the LTV was off, so its
HDMI audio device did not exist and OBS's one-shot monitor init failed (log: `audio_monitor_init:
start failed: -66680`); OBS never retries. `projector/projector.py kick` toggles Mic/Aux monitoring
off/on to re-open the device (no restart); `open` does it automatically.
Check with `ps -o rss= -p <pid>` when the machine feels wrong.

## Which OBS is which (Dock / app switcher)

Each instance runs from its own renamed clone of `OBS.app`: **OBS Main**, **OBS Twitch**,
**OBS YouTube**, **OBS Projector** (`/Applications/*.app`). They are APFS clones
(`cp -cR`, no extra disk) with `CFBundleName`/`CFBundleDisplayName` changed and the bundle
ad-hoc re-signed (`codesign --force --deep --sign -`). **Bundle ids differ** (2026-11-13):
**OBS auto-update is a live hazard:** Sparkle silently replaced `/Applications/OBS.app` with 33.0.1 on
2026-11-02 while the 32.1.2 process kept running; it only bit on 2026-11-13 when main was relaunched
(33.x: shaderfilter ABI + Elgato avcapture broken, Virtual Camera extension replaced). Fixed by
reinstalling the notarized 32.1.2 dmg as `OBS.app` (33.0.1 parked as `OBS-33.0.1.app`) and
`defaults write com.obsproject.obs-studio SUEnableAutomaticChecks/SUAutomaticallyUpdate -bool false`
(both were TRUE). Check with `PlistBuddy -c 'Print CFBundleShortVersionString' /Applications/OBS.app/Contents/Info.plist`
before any relaunch. Custom plugins live in `~/Library/Application Support/obs-studio/plugins`, not in the bundle.

main must run from the STOCK `/Applications/OBS.app` (launching it from `OBS Main.app` on 2026-11-13 produced
"Virtual camera not installed": the camera system extension is only accepted from the Apple/OBS-signed
bundle, an ad-hoc re-signed clone cannot activate it — so `OBS Main.app` is unused), the relays are `com.obsproject.obs-studio.twitch` / `.youtube` / `.projector`. macOS keeps
ONE camera/microphone permission record per bundle id, so while all four shared the id each
differently-signed clone overwrote the others' grant: every launch re-prompted "OBS Twitch
would like to access the microphone", and until Allow was clicked the instance sat in
startup ("OBS is not ready") retrying `coreaudio_init_buffer … 2003332927` on the Elgato.
With unique ids each clone is asked once and remembered. `launch_dual.sh` picks
the right bundle per instance and falls back to `OBS.app` if a clone is missing.
**Plugin updates (obs-shaderfilter, stereo-splat) must go into every clone**, or delete
the clones and re-run the three-line recipe above. System Events still names every
process "OBS" (that is the executable name); match by pid as `projector/projector.py` does.

## Machine

Mac mini **M2, 8 cores, 8 GB RAM**. Four OBS instances + daemons are near the memory
ceiling; keep relays shader-free and prefer VideoToolbox. OBS pinned to 32.1.2.

## Open items

- Camera convergence (`sbs align` on `camera_chain`) is tied to the current zoom;
  auto-converge from a measured median disparity (`tools/stereo_field.py converge`) is the natural next step.
- Google OAuth app for `youtube_live` is still in *Testing*: re-run `yt_live.py auth`
  weekly until "Publish app" is enabled.

## Camera feedback frame (2026-12-19, updated 2026-12-20)

A camera picture sent back INTO the synth, closing a loop through the room:

```
StereoPi stage (or room) ─► main scene `camera_feedback` ─► fullscreen projector on the Mac's
HDMI output (display `MACROSILICON`, 1280x720, 60 Hz) ─► HDMI-to-composite converter ─► Edirol V4
(mixed there with another loop) ─► video synth ─► Elgato ─► main's synth layer
```

Main scene `camera_feedback`: both eyes of the stage or room camera laid over each other in one
mono 1920x1080 frame. Filters on the scene: `sbs overlay` (`sbs_overlay.shader`: blend mode,
converge, balance, gain) then `crop to 1920`. It is not part of the program and costs nothing
until a projector shows it (measured with the projector open: main still 30 fps).

It is a scene in main, not its own instance, because each Blackmagic box feeds one OBS instance
and the single OBS Virtual Camera is already carrying main's program. The stage picture arrives
keyed and masked (main's `camera` filter sits on that input); the room picture is raw.

**Where it is saved.** OBS keeps the scene and filters in main's scene collection, which is NOT
in git, and never saves projector windows. The repo copy is
[`obs_config/camera_feedback.json`](obs_config/camera_feedback.json): which camera, the overlay
settings, and the size of the output display. `tools/camera_feedback.py`:

| command | does |
|---|---|
| `setup` | create the scene, camera items and filters (idempotent) |
| `use stage\|room` | which camera |
| `set mode=… converge_px=… balance=… gain=…` | overlay settings (mode 0 average, 1 add, 2 screen, 3 lighten, 4 difference) |
| `auto` | measure the eye offset from one frame and set `converge_px` (depth_sidecar venv) |
| `fill` | measure the picture's left and right edges and set `stretch_x` / `center_x` so it fills the frame width |
| `reload` | recompile `sbs_overlay.shader` after editing it (recreates the filter with its settings) |
| `save [N]` | write the live settings to the json; N = monitor index of the output display |
| `restore [--open]` | setup + apply the json; `--open` opens the projector on the display of the saved size |
| `monitors`, `open N`, `shot [FILE]` | list displays, open the projector by index, save the frame |

After changing settings you want kept, run `save` and commit the json. `launch_dual.sh` and
`tools/relaunch_main.sh` run `restore --open` after main comes up, so the output returns by
itself. If two attached displays are 1280x720 it opens nothing and says so.

**Lining the eyes up.** As shot, the two eyes sit about 11% of the frame width apart at the stage
subject, so the overlay shows a double picture. `auto` cancels that (converge 54 on 2026-12-20).
Re-run it after moving the camera or changing the stage camera's own convergence. One shift fits
one depth: objects nearer or farther than the subject stay slightly doubled. A vertical offset
of about 1% of the height is not corrected.

**Filling the width (2026-12-28).** The camera picture sits in a window narrower than the frame
(about 72% wide on 2026-12-28), so the feedback frame had black bars at the sides. `fill`
stretches the overlay sideways to remove them (`stretch_x` 1.39). Width only: shapes come out
that much wider, a circle becomes an ellipse. Re-run it after changing the stage camera's window
or crops.

**Opacity: two sliders (2026-12-21).** The `camera` filter sits on the camera INPUT, so its
Opacity fades the camera everywhere it is used: the program layer and this feedback frame.
Turning it down starved the synth of feedback and the synth picture went dark with it (measured:
opacity 1.0 -> 0.3 took the synth return from about 12 to 0.2 of 255). Program-only fading is
now a separate filter, **`layer opacity`** (OBS Color Correction, only its Opacity used) on the
nested scene `stage`; the feedback scene takes the camera before that point. Cost about 0.5 ms.
Keep the camera filter's Opacity at 1 unless the feedback should fade too. On the control
surface it is "Program layer" at the bottom of the Stage camera tab.

Separately, Key amount below 1 leaves the rejected (black) part of the camera partly opaque
over the whole frame: at 0.83 it covers the synth with 17% black everywhere.

**Brightness.** A keyed stage on black is dim in 50/50 average; add at gain 2 is the current
setting. Lower the gain or use lighten if it clips on the V4.

**Things that have gone wrong.** The projector on that output was once replaced by a raw
`StereoPi room` projector (2026-12-20): the synth then showed a frozen room still, side by side.
Check main's window list for `Projector - Source: camera_feedback`. The converter is set to
NTSC, so the output display must run at 60 Hz: plain 1280x720 60 Hz, BetterDisplay mode 15 (not the
HiDPI variant macOS picked after the 2026-12-28 restart, which quadruples the pixels, and not 50 Hz,
which it was wrongly left at until 2026-12-28).
