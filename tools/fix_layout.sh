#!/bin/zsh
# fix_layout.sh — put the rig's windows where they belong once the displays are all present.
# Run by tools/sidecar/reconnect.sh after Sidecar connects (on 2026-12-31 the iPad joined two
# minutes AFTER the boot hooks had placed the projectors, so nothing landed right), or by hand.
#   Sidecar = main display with main OBS's control window and Terminal
#   VITURE  = Program projector          converter HDMI = camera_feedback projector at 720p60
cd "${0:A:h}/.." || exit 1
B=/Applications/BetterDisplay.app/Contents/MacOS/BetterDisplay
$B set -name=sublinguist -main=on >/dev/null 2>&1
# the converter's HDMI output must be plain 1280x720 60 Hz (it is set to NTSC); macOS falls back to 50 Hz
for d in MACROSILICON "Generic Display"; do
  m=$($B get -name="$d" -displayModeList 2>/dev/null | grep -E "^[0-9]+ - 1280x720 60Hz" | grep -v HiDPI | head -1 | awk '{print $1}')
  [ -n "$m" ] && { $B set -name="$d" -displayModeNumber=$m >/dev/null 2>&1; echo "converter ($d): mode $m, 720p60"; break; }
done
sleep 3
control_bridge/.venv/bin/python3 tools/after_launch.py 2>&1 | tail -3
depth_sidecar/.venv/bin/python3 tools/camera_feedback.py restore --open 2>&1 | head -1
pid=$(pgrep -f "websocket_port 4455" | head -1)
[ -n "$pid" ] && osascript <<A >/dev/null 2>&1
tell application "System Events"
  tell (first process whose unix id is $pid)
    repeat with w in (every window whose name starts with "OBS ")
      set position of w to {0, 25}
      set size of w to {1024, 743}
    end repeat
  end tell
  try
    tell process "Terminal" to tell window 1
      set position to {0, 25}
      set size to {1024, 743}
    end tell
  end try
end tell
A
echo "layout done"
