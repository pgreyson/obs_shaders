# Tuning guide: where each control is happy

Started 2026-12-11. This is the short list of values that are known to work on this rig, how
each was found, and what goes wrong outside them. It is not a description of every slider:
the control surface's info buttons (`control_surface/info.yaml`) do that.

Each entry is marked by how much it can be trusted:

- **measured**: found by a test on this rig, with the date.
- **working**: the value in use when things looked right; not tested for limits.
- **open**: no good range known yet.

Units: all depths are canvas px of disparity, + toward the viewer, 0 = both eyes identical.
One eye is 1920 px wide.

## 1. Frame budget (the constraint behind everything else)

Main must render a frame in under **33.3 ms** to hold 30 fps. The GPU is shared by five OBS
instances and four displays, so anything that draws anywhere costs main time.

| Item | Cost on main | Status |
|---|---|---|
| Synth chain alone (colour, depth bake, splat, pillar box) | about 24 ms | measured 2026-12-11 |
| Stage camera layer, plain key, no fill | about 2 to 3 ms | measured 2026-12-11 |
| Stage camera key hole fill (any radius above 0) | 2.5 to 7 ms, depends on the picture | measured |
| Main's own preview pane | about 10 ms | measured |
| The four relay preview panes together | about 7 ms | measured |
| LTV projector switched on | about 8 ms before the fixes below | measured |
| Splat Smooth follow (any value above 0) | about 2.5 ms | measured |
| Splat Mesh step 4 instead of 8 | about 1.5 ms | measured |
| Pillar box | about 2 ms | measured |

Happy state: **all OBS preview panes off** (the launch scripts do this), relay windows
minimized or previews off, LTV at **1920x1080, 30 Hz, not scaled**. With that, main runs at
about 26 ms with the stage camera on.

Check it: `~/Library/Logs/obs_frame_time.csv` has a row every 10 s. Compare settings properly
with `tools/frame_log.py ab ...` (interleaved rounds); single short readings on this rig are
not reliable.

## 2. Depth: the comfortable range

| What | Value | Status |
|---|---|---|
| Comfortable range in the Viture, splat Plane | **-50 to +500** | measured 2026-12-10 (flat dot field, floating window on) |
| Same range as displayed disparity (after the 0.8 pillar box) | -40 to +400 | derived |
| Most relaxed plane | not found yet | open |

The scope strip on the control surface draws this range as the pale band. Bars outside it
turn orange and the readout says OUT.

## 3. Synth depth (stereo splat)

| Control | Happy value | Why | Status |
|---|---|---|---|
| Budget | 500 | near limit of the comfortable range | measured |
| Far limit | -50 | far wall of the comfortable range | measured |
| Plane | 200 to 300 | middle of the range; 222 to 300 in use | working |
| Thickness | 60 to 105 | above this, colour edges tear unless Smooth follow is up | working |
| Anchor | 0.95 | Thickness then grows away from the viewer, the front stays put | working |
| Floating window | on | removes the strips only one eye sees; frame follows the picture's depth | measured |
| Fit to content | either | on = Thickness means the picture's real spread, not the colour wheel's | measured |
| Fit max stretch | 6 | higher opens flat pictures further but shows stepping | working |
| Fit overshoot | 15 % | stray colours stop this far beyond the field's edges | measured |
| Smooth follow | 10, or 0 when the frame budget is tight | see section 1 | working |
| Mesh step | 4; 8 saves time | coarser mesh softens the displacement | working |

Known trap: with Fit off, a picture in one colour family uses almost none of the Thickness
(3 px of 101 measured on a mostly blue patch). Depth bake **Hue rotation** decides which
colours are near and far; turning it redistributes the picture inside the field.

Open: good ranges for the synth colour and depth bake sliders.

## 4. Stage camera

### At the camera (the Pi)

`/boot/stereopi.conf` on the stage Pi; restart the camera manager after a change (kill
`stereopi-receiver`, the wrapper restarts it; `raspivid` must then show the new options).

| Setting | Happy value | Why | Status |
|---|---|---|---|
| `metering` | `spot` | exposes for the object in the centre, not the dark average | measured 2026-12-11 |
| `exposure` | `spotlight` | mode for a bright subject in dark surroundings | measured |
| `ev` | **-10** | -4 still clipped the object to white; -10 shows its gradations | measured |

Before (auto, matrix, 0): the black stage read 0.5 brightness and 4.7 % of the frame was
clipped white. After: 95 % of the frame is below 0.06 and 0.3 % is clipped. Backup of the old
file: `/boot/stereopi.conf.bak-20261211`.

`/boot/config.txt` on both Pis has `hdmi_drive=2` and `hdmi_ignore_edid=0xa5000080`, so they
send proper HDMI whether or not the capture box had power when they booted. Without these a
power cut gives a garbled picture.

### Key (with the exposure above)

| Control | Happy value | Why | Status |
|---|---|---|---|
| Key source | luma | the stage is black, brightness is the whole signal | measured |
| Threshold | 0.05 | just above the black floor (noise sits below 0.01, light spill up to 0.06) | measured, one scene |
| Edge ramp | 0.08 | the rim fades over 0.05 to 0.13 instead of showing a dark outline | working |
| Key amount | **1.0** | below 1 the unkeyed background stays as a veil with a visible frame | measured |
| Key gain, gamma, contrast | 1 | no conditioning needed once the stage is black | measured |
| Key brightness | 0 | same | measured |
| Fill radius | **0** | not needed: dim parts of the object are still above the threshold; saves 2.5 to 7 ms | measured |

If the veil comes back: Key amount is below 1, or the camera has gone back to auto exposure.

### Position and look

| Control | Value in use | Note | Status |
|---|---|---|---|
| Convergence | -240 to -170 | lands the stage at about +140 to +200 displayed, inside the comfortable range; read it on the scope's yellow "S" bar | working |
| Left y | -72.75 | corrects a large vertical offset between the eyes; the scope still showed about -15 to -29 px residual | open |
| Window width / offset / shift | set automatically | locked to the synth's frame by `tools/field_probe.py` (width = 0.8 x 1920 - 0.8 x Plane, offset = 0.8 x Plane); moving them by hand is undone within a second | measured 2026-12-11 |
| Mask image | `vortex` or `edges`, picked with the Mask selector on the Stage camera tab | `edges` covers the glass box's straight edges (18% of the camera frame); `vortex` keeps only the inside of the dish (23%). Files in `obs_config/masks/stage/`; remake with `tools/camera_mask.py make stage edges` or `vortex` after the rig moves | measured 2026-12-12 |
| Mask level | 0 | the stage beside the covered strips measures 0.000, so black matches; raise only if the strips show darker than the stage with Key amount below 1, and keep it under the key Threshold | measured |
| Crop top / bottom | 0 | cut the camera picture; the rest is enlarged to fill, so a crop never leaves a gap | measured |
| Edge feather | 9 | same | working |
| Grading (black level, gain, contrast, gamma, brightness) | neutral (0, 1, 1, 1, 0) | reset 2026-12-11 with the exposure change; the earlier look is saved in `obs_config/stage_camera_before_exposure_2026-12-11.json` | open |
| Blend mode | Normal | Screen or Add make black vanish without a key | working |

The camera always fills its window (since 2026-12-11): the shader enlarges the picture by the
smallest factor that covers the window in both eyes after the per-eye trims and crops. With
Left y at -72.75 that factor is about 1.13; splitting the vertical trim between the eyes
(Left y -36.75, Right y +36.75) would need only 1.07.

The filter is on the `StereoPi stage` input (not the `stage` scene), with `canvas_scale = 2`.

## 5. Room camera

| Item | State | Status |
|---|---|---|
| Pi HDMI config | fixed, same as stage | measured |
| Pi exposure | still `auto` / `matrix` / `ev 0` | open |
| Filter placement | still on the `room` scene (full width, the expensive placement) | open |

## 6. Displays

| Display | Happy mode | Why | Status |
|---|---|---|---|
| LTV projector | 1920x1080, 30 Hz, not scaled (BetterDisplay mode 88) | the scaled 4K 60 Hz default cost about 3.5 ms on main | measured |
| Viture | 3840x1080, 60 Hz | only mode offered | working |
| iPad (Sidecar) | static content only | a moving picture on it is video-encoded continuously (about 4 ms on main) | measured |
