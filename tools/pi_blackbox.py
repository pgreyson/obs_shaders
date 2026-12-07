#!/usr/bin/env python3
"""pi_blackbox — flight recorder for the StereoPis.

The Pis keep their logs in RAM (root is read-only, /var/log is tmpfs), so after a stall and a
power cycle nothing is left to explain it. This samples each Pi over its web console every
SAMPLE_S and appends to a file on the mini:

  * one line of vitals: uptime/load, SoC temp, throttle flags, free RAM, tmpfs use, GPU heap,
    Wi-Fi signal, raspivid CPU ticks;
  * any NEW kernel/journal lines of priority warning or worse since the last sample.

When a Pi stops answering, the lines just before the gap are the evidence.
Log: ~/Library/Logs/pi_blackbox/<name>.log (rotated at 20 MB, one old file kept).

Run detached (see launch_dual.sh):
  nohup control_bridge/.venv/bin/python3 tools/pi_blackbox.py > /tmp/pi_blackbox.log 2>&1 &
"""
import html, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pi_watchdog as w  # noqa: E402  (console(), resolve(), MACS)

SAMPLE_S = 30.0
RESOLVE_EVERY_S = 300.0
LOG_DIR = os.path.expanduser("~/Library/Logs/pi_blackbox")
MAX_BYTES = 20e6


def run(host, cmd, timeout=6):
    out = w.console(host, cmd, timeout)
    return None if out is None else html.unescape(out).strip()


def first(pattern, text, default="?"):
    m = re.search(pattern, text or "", re.S)
    return m.group(1).strip() if m else default


def vitals(host):
    up = run(host, "uptime")
    if up is None:
        return None
    free = run(host, "free -m") or ""
    df = run(host, "df -m") or ""
    iw = run(host, "iwconfig wifi0") or ""
    reloc = run(host, "vcdbg reloc stats") or ""
    _, ticks = w.raspivid_ticks(host)
    return " | ".join([
        "up " + first(r"up\s+(.*?),\s+\d+ user", up) + " load " + first(r"load average: (\S+)", up),
        (run(host, "vcgencmd measure_temp") or "temp=?"),
        (run(host, "vcgencmd get_throttled") or "throttled=?"),
        "avail_mb=" + first(r"Mem:(?:\s+\d+){5}\s+(\d+)", free),
        "shm_mb=" + first(r"tmpfs\s+\d+\s+(\d+)\s+\d+\s+\d+% /dev/shm", df),
        "log_mb=" + first(r"tmpfs\s+\d+\s+(\d+)\s+\d+\s+\d+% /var/log", df),
        "gpu_free=" + first(r"(\d+M) free memory", reloc) + " fails=" + first(r"alloc_fails\s*:\s*(\d+)", reloc),
        "wifi=" + first(r"Signal level=(-?\d+ dBm)", iw) + " " + first(r"Bit Rate=(\S+ \S+)", iw),
        "ap=" + first(r"Access Point: (\S+)", iw),      # mesh: a change here is a roam
        f"raspivid_ticks={ticks}",
    ])


class Box:
    def __init__(self, name):
        self.name, self.seen, self.down_since = name, set(), None
        self.path = os.path.join(LOG_DIR, name.replace(" ", "_") + ".log")

    def write(self, text):
        if os.path.exists(self.path) and os.path.getsize(self.path) > MAX_BYTES:
            os.replace(self.path, self.path + ".1")
        with open(self.path, "a") as f:
            for line in text.splitlines():
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")

    def sample(self, host):
        v = vitals(host)
        if v is None:
            if self.down_since is None:
                self.down_since = time.time()
                self.write(f"UNREACHABLE at {host}")
            return
        if self.down_since is not None:
            self.write(f"REACHABLE again at {host} after {time.time() - self.down_since:.0f} s")
            self.down_since = None
        self.write(v)
        j = run(host, "journalctl -k -p warning -n 40 --no-pager -o short-monotonic", 10) or ""
        j2 = run(host, "journalctl -p warning -n 40 --no-pager -o short-monotonic", 10) or ""
        new = [l for l in dict.fromkeys((j + "\n" + j2).splitlines())
               if l.strip() and not l.startswith("--") and l not in self.seen]
        if new:
            self.seen.update(new)
            if len(self.seen) > 5000:
                self.seen = set(new)
            self.write("\n".join("  J " + l for l in new))


def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    boxes = {n: Box(n) for n in w.MACS}
    hosts, resolved = {}, 0.0
    while True:
        t0 = time.time()
        if t0 - resolved > RESOLVE_EVERY_S or any(b.down_since for b in boxes.values()):
            resolved = t0
            for n in boxes:
                hosts[n] = w.resolve(n)
        for n, b in boxes.items():
            try:
                b.sample(hosts[n])
            except Exception as e:
                b.write(f"sample error {e!r}")
        time.sleep(max(5.0, SAMPLE_S - (time.time() - t0)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
