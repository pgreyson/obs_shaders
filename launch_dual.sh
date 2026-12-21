#!/usr/bin/env bash
# launch_dual.sh — start the four OBS instances (main + three relays).
#
# Instance 1: main pipeline — Elgato in, full-SBS out (shaders live here).
#   profile = elegato->full_sbs       (canvas 3840×1080)
#   scene   = elegato->full_sbs
#   obs-websocket port = 4455
#   Also runs the virtual camera (its program feed), which instance 2 consumes.
# Instance 2: stream relay — instance 1's program in, squash/letterbox out.
#   profile = full_sbs->twitch        (canvas 1920×1080, VideoToolbox)
#   scene   = full_sbs->twitch        (scenes: half_sbs squash, full_sbs letterbox)
#   obs-websocket port = 4456
#
# Instance 3: YouTube relay — same as instance 2 but letterboxed to YouTube.
#   profile = full_sbs->youtube       (canvas 1920×1080, VideoToolbox h264)
#   scene   = full_sbs->youtube       (clone of full_sbs->stream; program = full_sbs)
#   obs-websocket port = 4457
#   youtube_live/yt_live.py manages its broadcast + thumbnail.
#
# Instance 4: projector relay — instance 1's program in, half-SBS squash out to the
#   3D projector display via a fullscreen Program projector; streams nowhere.
#   profile = full_sbs->projector     (canvas 1920×1080; Audio monitoring → projector HDMI)
#   scene   = full_sbs->projector     (clone of full_sbs->stream; program = half_sbs)
#   obs-websocket port = 4458
#   projector/projector.py opens the fullscreen projector + sets the monitoring device.
#
# The control_bridge daemon talks to instances 1+2 via their websocket ports.

set -euo pipefail

# One renamed clone of OBS.app per instance so the Dock / app switcher show which is
# which (APFS clones: near-zero disk; Info.plist CFBundleName/DisplayName changed and the
# bundle ad-hoc re-signed — see SIGNAL_CHAIN.md). Relays carry their own CFBundleIdentifier
# (com.obsproject.obs-studio.twitch/.youtube/.projector) so macOS remembers each one's
# camera/mic permission; main keeps the stock id for the Virtual Camera extension.
# Plugin updates must be applied to each.
OBS_APP="/Applications/OBS.app"               # fallback
OBS_APP_MAIN="/Applications/OBS.app"         # NOT the clone: the Virtual Camera system extension only installs from the Apple-signed bundle
OBS_APP_TWITCH="/Applications/OBS Twitch.app"
OBS_APP_YOUTUBE="/Applications/OBS YouTube.app"
OBS_APP_PROJECTOR="/Applications/OBS Projector.app"
for a in "$OBS_APP_MAIN" "$OBS_APP_TWITCH" "$OBS_APP_YOUTUBE" "$OBS_APP_PROJECTOR"; do [ -d "$a" ] || { echo "missing $a — falling back to $OBS_APP"; OBS_APP_MAIN=$OBS_APP; OBS_APP_TWITCH=$OBS_APP; OBS_APP_YOUTUBE=$OBS_APP; OBS_APP_PROJECTOR=$OBS_APP; break; }; done

VITURE_PROFILE='elegato->full_sbs'
VITURE_COLLECTION='elegato->full_sbs'
VITURE_WS_PORT=4455

PROJECTOR_PROFILE='full_sbs->twitch'
PROJECTOR_COLLECTION='full_sbs->twitch'
PROJECTOR_WS_PORT=4456

YOUTUBE_PROFILE='full_sbs->youtube'
YOUTUBE_COLLECTION='full_sbs->youtube'
YOUTUBE_WS_PORT=4457

HALFSBS_PROFILE='full_sbs->projector'
HALFSBS_COLLECTION='full_sbs->projector'
HALFSBS_WS_PORT=4458

# Recordings and the archive live on the Mac Studio's shares; mount them if a restart dropped them.
"$(cd "$(dirname "$0")" && pwd)/tools/mount_shares.sh" >> /tmp/mount_shares.log 2>&1 &

echo "Stopping any existing OBS instances..."
# OBS sometimes hangs on a hidden "save changes?" dialog and ignores both
# osascript quit and SIGTERM. Try the polite paths, then escalate to KILL
# for any PIDs that are still alive — we have nothing in the UI worth
# preserving since OBS auto-saves scene collections every minute.
osascript -e 'tell application "OBS" to quit' >/dev/null 2>&1 || true
sleep 1
for pid in $(pgrep -f "OBS[ A-Za-z]*.app/Contents/MacOS/OBS" 2>/dev/null); do
    kill -TERM "$pid" 2>/dev/null || true
done
sleep 2
for pid in $(pgrep -f "OBS[ A-Za-z]*.app/Contents/MacOS/OBS" 2>/dev/null); do
    echo "  PID $pid did not exit on TERM, sending KILL"
    kill -KILL "$pid" 2>/dev/null || true
done
# Final guard: wait until they're truly gone before launching new ones,
# else the new `open -n` calls can race with the dying processes.
for _ in 1 2 3 4 5; do
    pgrep -f "OBS[ A-Za-z]*.app/Contents/MacOS/OBS" >/dev/null 2>&1 || break
    sleep 1
done

echo "Launching Viture instance (ws :$VITURE_WS_PORT)..."
# Previews off at launch: every OBS window's preview pane is a second full render at display
# rate. Measured 2026-12-11: main's pane cost main ~10 ms per frame, the four relays' panes ~7 ms
# more between them. The picture is watched on the projectors, not in these panes. To see one
# again: right-click the grey preview area in that OBS window > Enable Preview.
sed -i '' 's/^PreviewEnabled=true$/PreviewEnabled=false/' "$HOME/Library/Application Support/obs-studio/user.ini" 2>/dev/null || true
open -n "$OBS_APP_MAIN" --args \
    --multi --disable-shutdown-check \
    --profile "$VITURE_PROFILE" \
    --collection "$VITURE_COLLECTION" \
    --websocket_port "$VITURE_WS_PORT" \
    --startvirtualcam

# Give OBS time to come up before launching the sibling so they don't race
# on shared config files (user.ini etc.).
sleep 3

echo "Launching Twitch relay instance (ws :$PROJECTOR_WS_PORT)..."
open -n "$OBS_APP_TWITCH" --args \
    --multi --disable-shutdown-check \
    --profile "$PROJECTOR_PROFILE" \
    --collection "$PROJECTOR_COLLECTION" \
    --websocket_port "$PROJECTOR_WS_PORT"

sleep 3

echo "Launching YouTube instance (ws :$YOUTUBE_WS_PORT)..."
open -n "$OBS_APP_YOUTUBE" --args \
    --multi --disable-shutdown-check \
    --profile "$YOUTUBE_PROFILE" \
    --collection "$YOUTUBE_COLLECTION" \
    --websocket_port "$YOUTUBE_WS_PORT"

sleep 3

echo "Launching half-SBS projector instance (ws :$HALFSBS_WS_PORT)..."
open -n "$OBS_APP_PROJECTOR" --args \
    --multi --disable-shutdown-check \
    --profile "$HALFSBS_PROFILE" \
    --collection "$HALFSBS_COLLECTION" \
    --websocket_port "$HALFSBS_WS_PORT"

sleep 3

# Archive instance (:4460): main's virtual camera at 3840x1080, records HEVC continuously
# (started and moved to /Volumes/Archive by tools/stream_archive.py). Streams nowhere.
if [ -d "/Applications/OBS Archive.app" ]; then
  echo "Launching archive instance (ws :4460)..."
  open -n "/Applications/OBS Archive.app" --args \
      --multi --disable-shutdown-check \
      --profile 'full_sbs->archive' \
      --collection 'full_sbs->archive' \
      --websocket_port 4460
fi

# Fullscreen the program output on the projector display (best effort: skipped if
# no projector-looking display is attached).
HERE="$(cd "$(dirname "$0")" && pwd)"
( sleep 12; "$HERE/control_bridge/.venv/bin/python3" "$HERE/projector/projector.py" open \
      || echo "  (projector display not found — plug it in and run: projector/projector.py open)" ) &

# Program output on the Viture + virtual camera check (tools/after_launch.py).
# Then the camera feedback frame: scene, overlay settings and its projector on the HDMI output
# that feeds the composite converter (obs_config/camera_feedback.json).
( "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/after_launch.py" || true
  "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/camera_feedback.py" restore --open || true ) &

# Audio watchdog: re-arms each instance's Elgato audio capture when it silently stalls
# (tools/audio_watchdog.py). Detached so it outlives this shell; skipped if already running.
if ! pgrep -f tools/audio_watchdog.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/audio_watchdog.py" > /tmp/audio_watchdog.log 2>&1 &
  echo "audio watchdog started (log: /tmp/audio_watchdog.log)"
fi

# Pi watchdog: reboots a StereoPi (via its web console) when its camera feed freezes in main
# and the Pi confirms the stall (tools/pi_watchdog.py). Detached; skipped if already running.
if ! pgrep -f tools/pi_watchdog.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/pi_watchdog.py" > /tmp/pi_watchdog.out 2>&1 &
  echo "pi watchdog started (log: /tmp/pi_watchdog.log)"
fi

# Pi flight recorder: the Pis keep logs in RAM, so sample their vitals and warnings every 30 s
# into ~/Library/Logs/pi_blackbox/ to explain the next stall (tools/pi_blackbox.py).
if ! pgrep -f tools/pi_blackbox.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/pi_blackbox.py" > /tmp/pi_blackbox.log 2>&1 &
  echo "pi flight recorder started (log: ~/Library/Logs/pi_blackbox/)"
fi

# Camera depth probe: measures where the enabled camera layers sit in depth every 20 s, for the
# control surface's depth scope (tools/field_probe.py). Needs the OpenCV venv.
# Frame-time log for main (tools/frame_log.py -> ~/Library/Logs/obs_frame_time.csv).
if ! pgrep -f tools/frame_log.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/frame_log.py" > /tmp/frame_log.log 2>&1 &
  echo "frame-time log started (~/Library/Logs/obs_frame_time.csv)"
fi

if ! pgrep -f tools/field_probe.py >/dev/null; then
  nohup "$HERE/depth_sidecar/.venv/bin/python3" "$HERE/tools/field_probe.py" > /tmp/field_probe.log 2>&1 &
  echo "camera depth probe started (log: /tmp/field_probe.log)"
fi

# Stream archive: keeps the archive instance recording, moves finished hourly files to
# /Volumes/Archive, expires them after 30 days. Detached; skipped if already running.
if ! pgrep -f tools/stream_archive.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/stream_archive.py" > /tmp/stream_archive.log 2>&1 &
  echo "stream archive started (log: /tmp/stream_archive.log)"
fi

# Memory guard: logs every instance's footprint, warns on the control surface when one has
# leaked, restarts the projector instance (only that one) if it does. Detached.
if ! pgrep -f tools/mem_guard.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/tools/mem_guard.py" >> /tmp/mem_guard.log 2>&1 &
  echo "memory guard started (log: /tmp/mem_guard.log)"
fi

# Touch control surface for the iPad (control_surface/server.py): every filter parameter of
# main on one page, http://<this mac>:8080/. Detached; skipped if already running. It
# reconnects to main by itself, so it does not care about launch order.
if ! pgrep -f control_surface/server.py >/dev/null; then
  nohup "$HERE/control_bridge/.venv/bin/python3" "$HERE/control_surface/server.py" > /tmp/control_surface.log 2>&1 &
  echo "control surface started (log: /tmp/control_surface.log)"
fi

echo
echo "All four OBS instances launched."
echo "Viture instance  : profile=$VITURE_PROFILE, collection=$VITURE_COLLECTION, ws=:$VITURE_WS_PORT"
echo "Projector instance: profile=$PROJECTOR_PROFILE, collection=$PROJECTOR_COLLECTION, ws=:$PROJECTOR_WS_PORT"
echo "YouTube instance  : profile=$YOUTUBE_PROFILE, collection=$YOUTUBE_COLLECTION, ws=:$YOUTUBE_WS_PORT"
echo "Half-SBS projector: profile=$HALFSBS_PROFILE, collection=$HALFSBS_COLLECTION, ws=:$HALFSBS_WS_PORT"
echo
echo "Next: start the control bridge with"
echo "  cd $(dirname "$0")/control_bridge && python3 bridge.py"
