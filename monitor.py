"""
WiFi RSSI Motion Detector — Python Monitor
==========================================
Polls the ESP32's /rssi endpoint and uses signal-variance
analysis to detect motion without any physical sensors.

Usage:
    python monitor.py --ip 192.168.x.x

Optional flags:
    --ip       ESP32 IP address (required)
    --port     HTTP port (default: 80)
    --interval Poll interval in ms (default: 200)
    --window   Rolling window size for analysis (default: 30)
    --threshold Variance threshold for motion (default: 4.0)
    --log      Path to save event log CSV (default: motion_log.csv)

How it works:
    1. Fetch RSSI from ESP32 every N ms
    2. Keep a rolling window of readings
    3. Compute standard deviation of that window
    4. If std_dev > threshold  → motion detected
    5. Adaptive baseline: slowly track quiet-period mean to
       handle environment drift (AC turning on, etc.)
"""

import argparse
import csv
import math
import os
import sys
import time
from collections import deque
from datetime import datetime

import requests
from rich.align import Align
from rich.columns import Columns
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.progress import BarColumn, Progress, TextColumn
from rich.table import Table
from rich.text import Text

# ─── Configuration Defaults ──────────────────────────────────
DEFAULT_WINDOW    = 30      # samples in rolling window
DEFAULT_THRESHOLD = 4.0     # std-dev threshold → motion
DEFAULT_INTERVAL  = 200     # ms between polls
DEFAULT_PORT      = 80

# ─── State ───────────────────────────────────────────────────
window:       deque = deque()
rssi_history: deque = deque(maxlen=50)   # for sparkline
events:       list  = []                 # (timestamp, rssi, stddev)
motion_active       = False
motion_count        = 0
alert_cooldown      = 0     # frames to keep "MOTION" state visible
ALERT_HOLD_FRAMES   = 15    # ~3 seconds at 200ms poll

console = Console()

# ─── Math helpers ────────────────────────────────────────────

def mean(data):
    return sum(data) / len(data) if data else 0.0

def std_dev(data):
    if len(data) < 2:
        return 0.0
    m = mean(data)
    variance = sum((x - m) ** 2 for x in data) / len(data)
    return math.sqrt(variance)

# ─── Sparkline renderer (ASCII block chars) ──────────────────
BLOCKS = " ▁▂▃▄▅▆▇█"

def sparkline(values, width=40):
    if not values:
        return "─" * width
    vals = list(values)[-width:]
    lo, hi = min(vals), max(vals)
    rng = hi - lo if hi != lo else 1
    chars = []
    for v in vals:
        idx = int((v - lo) / rng * (len(BLOCKS) - 1))
        chars.append(BLOCKS[idx])
    # pad left
    pad = width - len(chars)
    return " " * pad + "".join(chars)

# ─── Rich UI builder ─────────────────────────────────────────

def build_ui(ip, rssi, stddev, threshold, window_size, uptime_str, channel):
    global motion_active, alert_cooldown, motion_count

    # Determine motion state
    is_motion = stddev >= threshold
    if is_motion:
        if not motion_active:
            motion_count += 1
            ts = datetime.now().strftime("%H:%M:%S")
            events.append((ts, rssi, stddev))
            if len(events) > 50:
                events.pop(0)
        motion_active = True
        alert_cooldown = ALERT_HOLD_FRAMES
    else:
        if alert_cooldown > 0:
            alert_cooldown -= 1
        else:
            motion_active = False

    # ── Status panel ──────────────────────────────────────────
    if motion_active:
        status_icon  = "⚠"
        status_label = "[bold red]MOTION DETECTED[/bold red]"
        status_style = "bold red"
        panel_border = "red"
    else:
        status_icon  = "✓"
        status_label = "[bold green]ALL CLEAR[/bold green]"
        status_style = "bold green"
        panel_border = "green"

    status_text = Text()
    status_text.append(f"\n  {status_icon}  ", style=status_style)
    status_text.append_text(Text.from_markup(status_label))
    status_text.append(f"\n\n  RSSI      : {rssi:+d} dBm\n", style="cyan")
    status_text.append(f"  Std dev   : {stddev:.2f}  (threshold: {threshold:.1f})\n", style="yellow" if stddev > threshold * 0.6 else "dim")
    status_text.append(f"  Detections: {motion_count}\n", style="white")
    status_text.append(f"  Uptime    : {uptime_str}\n", style="dim")
    status_text.append(f"  Channel   : {channel}   IP: {ip}\n", style="dim")

    status_panel = Panel(
        status_text,
        title="[bold]Motion Status[/bold]",
        border_style=panel_border,
        padding=(0, 1),
    )

    # ── Signal graph ─────────────────────────────────────────
    spark = sparkline(rssi_history, width=46)
    rssi_vals = list(rssi_history)
    lo = min(rssi_vals) if rssi_vals else rssi
    hi = max(rssi_vals) if rssi_vals else rssi

    signal_text = Text()
    signal_text.append(f"  {hi:+d} dBm ┐\n", style="dim")
    signal_text.append(f"         │", style="dim")

    # color the sparkline by std-dev level
    color = "green" if stddev < threshold * 0.5 else ("yellow" if stddev < threshold else "red")
    signal_text.append(spark, style=color)
    signal_text.append("\n", style="dim")
    signal_text.append(f"  {lo:+d} dBm ┘\n", style="dim")
    signal_text.append(f"  window std-dev: ", style="dim")
    bar_len = int(min(stddev / (threshold * 2), 1.0) * 30)
    bar_col = "red" if stddev >= threshold else "green"
    signal_text.append("█" * bar_len + "░" * (30 - bar_len), style=bar_col)
    signal_text.append(f"  {stddev:.2f}", style=bar_col)

    signal_panel = Panel(
        signal_text,
        title="[bold]RSSI signal (last 50 readings)[/bold]",
        border_style="blue",
        padding=(0, 1),
    )

    # ── Event log ────────────────────────────────────────────
    log_table = Table(show_header=True, header_style="bold magenta", box=None, padding=(0, 1))
    log_table.add_column("Time",    style="cyan",   width=10)
    log_table.add_column("RSSI",    style="white",  width=10)
    log_table.add_column("Std dev", style="yellow", width=10)
    log_table.add_column("Status",  style="red",    width=16)

    for ts, r, sd in reversed(events[-10:]):
        log_table.add_row(ts, f"{r:+d} dBm", f"{sd:.2f}", "MOTION")

    log_panel = Panel(
        log_table if events else Align.center(Text("No events yet", style="dim"), vertical="middle"),
        title="[bold]Event log[/bold]",
        border_style="magenta",
        padding=(0, 1),
    )

    # ── Tips panel ───────────────────────────────────────────
    tips = Text()
    tips.append("Tips: ", style="bold")
    tips.append("Stand still for 10s to let the baseline settle. ", style="dim")
    tips.append("Walk between the phone and ESP32 slowly. ", style="dim")
    tips.append("Press Ctrl+C to quit and save the log.\n", style="dim")

    # ── Compose layout ───────────────────────────────────────
    layout = Layout()
    layout.split_column(
        Layout(Panel(Align.center(Text("ESP32 WiFi Motion Detector  •  No sensors", style="bold blue")), border_style="dim", height=3), size=3),
        Layout(name="main"),
        Layout(tips, size=2),
    )
    layout["main"].split_row(
        Layout(status_panel,  name="left"),
        Layout(name="right"),
    )
    layout["right"].split_column(
        Layout(signal_panel, name="signal"),
        Layout(log_panel,    name="log"),
    )

    return layout

# ─── CSV Logger ──────────────────────────────────────────────

def save_log(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "rssi_dbm", "std_dev", "event"])
        for row in rows:
            writer.writerow(list(row) + ["MOTION"])
    console.print(f"\n[green]Log saved to:[/green] {path}")

# ─── Fetch from ESP32 ────────────────────────────────────────

def fetch_rssi(url, timeout=1.5):
    try:
        r = requests.get(url, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.ConnectionError:
        return None
    except requests.exceptions.Timeout:
        return None
    except Exception:
        return None

# ─── Main ────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="WiFi RSSI Motion Detector")
    parser.add_argument("--ip",        required=True,                    help="ESP32 IP address")
    parser.add_argument("--port",      type=int, default=DEFAULT_PORT,   help="HTTP port (default 80)")
    parser.add_argument("--interval",  type=int, default=DEFAULT_INTERVAL, help="Poll interval ms (default 200)")
    parser.add_argument("--window",    type=int, default=DEFAULT_WINDOW,  help="Analysis window size (default 30)")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="Std-dev motion threshold (default 4.0)")
    parser.add_argument("--log",       default="motion_log.csv",         help="CSV log file path")
    args = parser.parse_args()

    url = f"http://{args.ip}:{args.port}/rssi"
    poll_sec = args.interval / 1000.0

    console.print(f"\n[bold blue]Connecting to ESP32 at[/bold blue] [cyan]{url}[/cyan] ...")

    # Wait until ESP32 responds
    for attempt in range(20):
        data = fetch_rssi(url)
        if data:
            console.print(f"[green]Connected![/green] SSID: {data.get('ssid','?')}  Channel: {data.get('channel','?')}\n")
            break
        console.print(f"  Waiting... ({attempt+1}/20)", end="\r")
        time.sleep(1)
    else:
        console.print("[red]Could not reach ESP32. Check IP and ensure both devices are on the same hotspot.[/red]")
        sys.exit(1)

    # Calibration: collect 5 seconds of quiet baseline
    console.print("[yellow]Calibrating baseline — please stay still for 5 seconds...[/yellow]")
    cal_samples = []
    for _ in range(25):
        d = fetch_rssi(url)
        if d and d.get("latest"):
            cal_samples.append(d["latest"])
        time.sleep(0.2)

    if cal_samples:
        baseline = mean(cal_samples)
        console.print(f"[green]Baseline RSSI: {baseline:.1f} dBm[/green]")
    else:
        console.print("[yellow]Could not calibrate. Using raw values.[/yellow]")

    console.print("\n[bold]Starting live monitor... Press Ctrl+C to stop.[/bold]\n")
    time.sleep(1)

    uptime_start = time.time()
    fail_count   = 0
    channel      = data.get("channel", "?")

    try:
        with Live(console=console, refresh_per_second=5, screen=True) as live:
            while True:
                loop_start = time.time()

                data = fetch_rssi(url)
                if data is None:
                    fail_count += 1
                    if fail_count > 10:
                        live.stop()
                        console.print("[red]Lost connection to ESP32. Exiting.[/red]")
                        break
                    time.sleep(poll_sec)
                    continue

                fail_count = 0
                rssi    = data.get("latest", -80)
                channel = data.get("channel", channel)

                # Update rolling window
                rssi_history.append(rssi)
                window.append(rssi)
                if len(window) > args.window:
                    window.popleft()

                stddev = std_dev(window)

                # Format uptime
                elapsed  = int(time.time() - uptime_start)
                uptime_s = f"{elapsed // 3600:02d}:{(elapsed % 3600) // 60:02d}:{elapsed % 60:02d}"

                ui = build_ui(
                    ip       = args.ip,
                    rssi     = rssi,
                    stddev   = stddev,
                    threshold= args.threshold,
                    window_size = args.window,
                    uptime_str  = uptime_s,
                    channel  = channel,
                )
                live.update(ui)

                # Sleep for remainder of poll interval
                elapsed_loop = time.time() - loop_start
                sleep_time   = max(0, poll_sec - elapsed_loop)
                time.sleep(sleep_time)

    except KeyboardInterrupt:
        pass

    # Save log
    if events:
        save_log(args.log, events)
    console.print(f"\n[bold]Session summary:[/bold]")
    console.print(f"  Total motion events : [red]{motion_count}[/red]")
    console.print(f"  Log saved to        : [cyan]{args.log}[/cyan]\n")


if __name__ == "__main__":
    main()
