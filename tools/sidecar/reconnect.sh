#!/bin/zsh
# reconnect.sh — run every 2 minutes by the login agent com.obs-shaders.sidecar.
# Reconnects Sidecar if it dropped, but never repeats an attempt that already failed under the
# same conditions: every failed attempt makes macOS put up an "Unable to Connect" dialog, and on
# 2026-12-25 (Wi-Fi off after a restart) the old every-2-minutes retry stacked up dozens of them.
# It tries again only when something changed: Wi-Fi power, or an iPad appearing/leaving on USB.
HERE="${0:A:h}"
STATE=/tmp/sidecar_reconnect.state
"$HERE/sidecar" list 2>/dev/null | grep -q '^\*' && { rm -f "$STATE"; exit 0; }
wifi=$(networksetup -getairportpower en1 2>/dev/null | awk '{print $NF}')
usb=$(ioreg -p IOUSB -w0 | grep -c -i 'iPad')
key="wifi=$wifi usb=$usb"
[ "$(cat "$STATE" 2>/dev/null)" = "$key" ] && exit 0
# one attempt only (--wait would retry every 10 s = one dialog per retry)
out=$("$HERE/sidecar" connect 2>&1); rc=$?
echo "$(date '+%F %T') [$key] $out"
if [ $rc -eq 0 ]; then rm -f "$STATE"
  # displays just changed: put the projectors and windows back where they belong
  sleep 5; "$HERE/../fix_layout.sh" 2>&1 | sed "s/^/  layout: /"
elif [[ "$out" != *"no iPad found"* ]]; then echo "$key" > "$STATE"   # "no iPad found" shows no dialog: keep trying
fi
exit 0
