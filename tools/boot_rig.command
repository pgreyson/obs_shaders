#!/bin/bash
# boot_rig.command — bring the whole rig up after a power cycle, unattended.
#
# Run at login by the launch agent tools/com.obs-shaders.rig.plist, which opens this file in
# Terminal on purpose: everything started here then runs under Terminal's privacy grants
# (microphone for the OWL, local network for the Pis, automation), exactly as when the rig is
# brought up by hand. Started straight from launchd those grants would be missing.
#
# Does nothing if main OBS is already running, so logging in again or double-clicking this
# never restarts a live rig. Steps:
#   1. wait for the network, 2. ./launch_dual.sh (five OBS instances + all the daemons),
#   3. control bridge, 4. Twitch stream, 5. YouTube broadcast + its watchdog.
# `boot_rig.command --no-streams` stops after step 3.     Log: /tmp/boot_rig.log
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="$HERE/control_bridge/.venv/bin/python3"
exec > >(tee -a /tmp/boot_rig.log) 2>&1
say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
note() { osascript -e "display notification \"$1\" with title \"OBS rig\"" 2>/dev/null || true; }

if pgrep -f "websocket_port 4455" >/dev/null; then
  say "main OBS is already running: nothing to do"; exit 0
fi
say "=== boot_rig: bringing the rig up ==="

# 1. network (the relays, the Pis and the shares all need it); carry on regardless after 2 min
for _ in $(seq 1 60); do ping -c1 -t2 192.168.50.1 >/dev/null 2>&1 && break; sleep 2; done
sleep 15   # let USB capture devices, the camera extensions and Sidecar settle
# OBS must start AFTER the displays are in place: on 2026-12-10 main came up before the Sidecar
# display had connected and could then create no new GL view at all (every projector and
# preview opened later stayed gray: "Failed to create pixel format"). Wait up to 2 min for it.
for _ in $(seq 1 24); do
  system_profiler SPDisplaysDataType 2>/dev/null | grep -q "Sidecar Display" && break
  "$HERE/tools/sidecar/sidecar" connect --wait 5 >/dev/null 2>&1 || true
  sleep 5
done
system_profiler SPDisplaysDataType 2>/dev/null | grep -q "Sidecar Display" && say "Sidecar display present" || say "no Sidecar display: starting anyway"
sleep 5

# 2. OBS instances + daemons
say "launch_dual.sh"
( cd "$HERE" && ./launch_dual.sh > /tmp/launch_dual.out 2>&1 < /dev/null )
for _ in $(seq 1 90); do nc -z localhost 4455 2>/dev/null && break; sleep 2; done
if ! nc -z localhost 4455 2>/dev/null; then
  say "main OBS never answered on :4455: giving up (see /tmp/launch_dual.out)"; note "Main OBS did not start"; exit 1
fi
sleep 10

# 3. control bridge (connects to main only at its own start-up)
if ! pgrep -f "[Pp]ython3? bridge\.py$" >/dev/null; then
  ( cd "$HERE/control_bridge" && nohup .venv/bin/python3 bridge.py > /tmp/owl_bridge.log 2>&1 < /dev/null & )
  say "bridge started"
fi
[ "$1" = "--no-streams" ] && { say "done (no streams)"; exit 0; }

# 4. Twitch: press Start Streaming on the relay once it has a picture from main
sleep 20
"$PY" - "$HERE" <<'EOF' && say "twitch: streaming" || { say "twitch: could not start the stream"; note "Twitch stream did not start"; }
import asyncio, sys, yaml, simpleobsws
async def main():
    cfg = yaml.safe_load(open(sys.argv[1] + "/control_bridge/config.yaml"))
    ws = simpleobsws.WebSocketClient(url="ws://127.0.0.1:4456", password=cfg["obs_instances"]["viture"]["password"])
    await asyncio.wait_for(ws.connect(), 10); await asyncio.wait_for(ws.wait_until_identified(), 10)
    if not (await ws.call(simpleobsws.Request("GetStreamStatus"))).responseData["outputActive"]:
        await ws.call(simpleobsws.Request("StartStream"))
    for _ in range(15):
        await asyncio.sleep(2)
        if (await ws.call(simpleobsws.Request("GetStreamStatus"))).responseData["outputActive"]:
            return 0
    return 1
sys.exit(asyncio.run(main()))
EOF

# 5. YouTube: new broadcast (needs a valid OAuth token: `yt_live.py auth` if this fails), then
#    the watchdog that keeps it alive. The watchdog is started either way.
if ( cd "$HERE/youtube_live" && .venv/bin/python3 yt_live.py go-live --start-obs ); then
  say "youtube: live"
else
  say "youtube: go-live FAILED (expired login? run: youtube_live/.venv/bin/python3 yt_live.py auth)"
  note "YouTube go-live failed: login may have expired"
fi
if ! pgrep -f "yt_live.py watch" >/dev/null; then
  ( cd "$HERE/youtube_live" && nohup .venv/bin/python3 yt_live.py watch > /tmp/yt_live.log 2>&1 < /dev/null & )
fi
say "=== boot_rig: done ==="
