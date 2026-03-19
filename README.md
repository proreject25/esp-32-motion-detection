# ESP32 WiFi Motion Detector — No Sensors!

Detects human motion using **WiFi signal strength (RSSI) fluctuation analysis**.
When a person walks through the room, their body absorbs and scatters radio waves,
causing the RSSI between the ESP32 and your phone hotspot to fluctuate.
Python detects those fluctuations in real time.

**Zero sensors. Zero extra hardware. Just an ESP32 and your phone.**

---

## How it works

```
Phone Hotspot  ~~~WiFi~~~  ESP32  ---HTTP--->  Python Monitor (laptop)
      |                      |                       |
 emits signal          reads RSSI              analyzes variance
                              |                       |
                   person walks through         ALERT if std-dev
                   → RSSI fluctuates!           exceeds threshold
```

The science: human bodies are 60-70% water, which strongly absorbs 2.4GHz
radio waves. When you move between the phone and the ESP32, you create a
"shadow" that appears as a dip and recovery in RSSI — typically a fluctuation
of 3–8 dBm in a normal room.

---

## What you need

| Item | Notes |
|---|---|
| ESP32 DevKit (any) | Any 38-pin or 30-pin variant |
| USB cable | To power the ESP32 |
| Mobile phone | Acts as WiFi hotspot |
| Laptop / PC | Connected to same hotspot, runs Python monitor |

No breadboard, no wires, no sensors — just the ESP32 board.

---

## Files

```
wifi_motion/
├── esp32_rssi_server.ino   ← Upload this to ESP32 (Arduino IDE)
├── monitor.py              ← Run this on your laptop
├── requirements.txt        ← Python dependencies
└── README.md
```

---

## Step-by-step setup

### 1. Set up your mobile hotspot
Enable hotspot on your phone (Settings → Hotspot).
Make sure it's **2.4 GHz** (not 5 GHz only — ESP32 only supports 2.4 GHz).

### 2. Configure and upload ESP32 firmware

Open `esp32_rssi_server.ino` in Arduino IDE.
Edit these two lines at the top:
```cpp
const char* WIFI_SSID     = "YourHotspotName";
const char* WIFI_PASSWORD = "YourHotspotPassword";
```

Install the `ArduinoJson` library:
- Tools → Library Manager → search **ArduinoJson** → install (Benoit Blanchon)

Select board:
- Tools → Board → **ESP32 Dev Module**
- Tools → Port → your COM port

Upload, then open Serial Monitor at **115200 baud**.
You will see:
```
[OK] Connected!
     IP address : 192.168.43.105
     SSID       : MyHotspot
     Channel    : 6
     RSSI now   : -55 dBm

--- Now run on your laptop: ---
    python monitor.py --ip 192.168.43.105
```

### 3. Connect your laptop to the same hotspot
Your laptop must be on the **same hotspot** as the ESP32.
This allows it to talk to the ESP32's HTTP server.

### 4. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 5. Run the Python monitor
```bash
python monitor.py --ip 192.168.43.105
```

Replace `192.168.43.105` with the IP shown in your Serial Monitor.

The monitor will:
1. Connect to the ESP32
2. Calibrate a 5-second quiet baseline (stand still!)
3. Show a live terminal dashboard with RSSI signal graph and motion alerts

---

## Command-line options

```
python monitor.py --ip 192.168.x.x [options]

Options:
  --ip         ESP32 IP address (required)
  --port       HTTP port (default: 80)
  --interval   Poll interval in ms (default: 200)
  --window     Rolling window size for analysis (default: 30)
  --threshold  Std-dev threshold for motion (default: 4.0)
  --log        CSV log output path (default: motion_log.csv)
```

### Tuning the threshold

| Environment | Try this |
|---|---|
| Very quiet room | `--threshold 3.0` (more sensitive) |
| Normal room | `--threshold 4.0` (default) |
| Noisy environment (AC, fans) | `--threshold 6.0` (less sensitive) |
| Large open space | `--threshold 5.0` |

### Example with tuning
```bash
# Very sensitive, fast polling, 40-sample window
python monitor.py --ip 192.168.43.105 --threshold 3.0 --interval 150 --window 40

# Noise-resistant for a room with an AC unit
python monitor.py --ip 192.168.43.105 --threshold 6.5 --window 50
```

---

## Placement tips for best detection

```
  [Phone Hotspot] ←——— 1–4 meters ———→ [ESP32]
                           ↑
                    Person walks HERE
                    (between the two)
```

- Place ESP32 and phone **1 to 4 meters apart**, line of sight preferred
- The detection zone is roughly the path **between** phone and ESP32
- Works best in an enclosed room with reflective walls
- Avoid placing near running fans, AC vents, or moving curtains (false positives)
- The more direct the line between phone and ESP32, the more sensitive

---

## Output: CSV event log

When you press Ctrl+C, the monitor saves `motion_log.csv`:
```
timestamp,rssi_dbm,std_dev,event
14:22:05,-62,5.83,MOTION
14:22:31,-59,6.12,MOTION
14:23:18,-65,4.91,MOTION
```

---

## Limitations

| Limitation | Notes |
|---|---|
| Detection zone | Mostly between phone and ESP32, not whole room |
| Sensitivity | Picks up large movements well; very slow movements may be missed |
| Interference | Other WiFi devices, microwave ovens, running fans add noise |
| Range | Best at 1–4 m; works up to ~8 m in open rooms |
| No tracking | Detects presence/motion, not location or direction |

---

## Possible extensions

- **Telegram alerts**: send a message when motion is detected (use `python-telegram-bot`)
- **Email alerts**: send an email via `smtplib` on each event
- **Matplotlib graph**: plot RSSI history as a visual chart in real time
- **Flask web dashboard**: serve the Python analysis as a web page
- **Multiple ESP32 nodes**: triangulate position using 2–3 ESP32 boards
- **Machine learning**: train a classifier on RSSI patterns for specific activities

---

*Built with Arduino (ESP32 core) + Python + Rich*
