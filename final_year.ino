#include <WiFi.h>
#include <WebServer.h>

// ─── YOUR MOBILE HOTSPOT CREDENTIALS ────────────────────────
const char* WIFI_SSID     = "Motion";
const char* WIFI_PASSWORD = "1234567890";
// ────────────────────────────────────────────────────────────

// How many RSSI samples to keep in the on-board rolling buffer
// Python does the heavy analysis; ESP32 just serves fresh data
const int   BUFFER_SIZE   = 30;
const int   SAMPLE_INTERVAL_MS = 10;  // sample every 100ms

// Circular buffer of raw RSSI readings
int rssiBuffer[BUFFER_SIZE];
int bufferHead = 0;       // points to the next write slot
int sampleCount = 0;      // total samples taken (caps at BUFFER_SIZE)

unsigned long lastSampleTime = 0;
unsigned long bootTime       = 0;

WebServer server(80);

// ─── RSSI Sampling ───────────────────────────────────────────

void sampleRSSI() {
  if (WiFi.status() != WL_CONNECTED) return;
  int rssi = WiFi.RSSI();
  rssiBuffer[bufferHead] = rssi;
  bufferHead = (bufferHead + 1) % BUFFER_SIZE;
  if (sampleCount < BUFFER_SIZE) sampleCount++;
}

// Return the most recent N samples as a JSON array
// (newest last, so Python can just append and pop from the left)
String buildSamplesJson(int n) {
  n = min(n, sampleCount);
  String arr = "[";
  for (int i = n - 1; i >= 0; i--) {
    int idx = ((bufferHead - 1 - i) + BUFFER_SIZE) % BUFFER_SIZE;
    if (i < n - 1) arr += ",";
    arr += String(rssiBuffer[idx]);
  }
  arr += "]";
  return arr;
}

// ─── HTTP Handlers ───────────────────────────────────────────

// GET /rssi — returns the last N samples (default 20)
// Python calls this every 200ms
void handleRSSI() {
  int n = 20;
  if (server.hasArg("n")) n = constrain(server.arg("n").toInt(), 1, BUFFER_SIZE);

  String json = "{";
  json += "\"rssi\":"       + buildSamplesJson(n) + ",";
  json += "\"latest\":"     + String(rssiBuffer[(bufferHead - 1 + BUFFER_SIZE) % BUFFER_SIZE]) + ",";
  json += "\"channel\":"    + String(WiFi.channel()) + ",";
  json += "\"ssid\":\""     + String(WiFi.SSID()) + "\",";
  json += "\"mac\":\""      + WiFi.BSSIDstr() + "\",";
  json += "\"uptime\":"     + String((millis() - bootTime) / 1000) + ",";
  json += "\"samples\":"    + String(sampleCount);
  json += "}";

  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "application/json", json);
}

// GET / — minimal HTML status page (open in phone browser as sanity check)
void handleRoot() {
  String html = "<!DOCTYPE html><html><head><meta charset='UTF-8'>";
  html += "<meta name='viewport' content='width=device-width,initial-scale=1'>";
  html += "<title>ESP32 RSSI Server</title>";
  html += "<style>body{font-family:monospace;background:#0f1117;color:#e2e8f0;padding:20px}";
  html += "h2{color:#3b82f6}.card{background:#1e2533;border-radius:10px;padding:16px;margin:12px 0}";
  html += ".val{font-size:24px;color:#22c55e;font-weight:bold}</style></head><body>";
  html += "<h2>ESP32 RSSI Server</h2>";
  html += "<div class='card'><p>Latest RSSI: <span class='val' id='r'>...</span> dBm</p>";
  html += "<p style='color:#64748b;font-size:13px;margin-top:8px'>Run monitor.py on your PC/laptop for full motion detection</p></div>";
  html += "<div class='card'><p style='color:#64748b;font-size:13px'>API endpoint: <b style='color:#94a3b8'>/rssi</b><br>";
  html += "SSID: " + String(WiFi.SSID()) + "<br>Channel: " + String(WiFi.channel()) + "</p></div>";
  html += "<script>setInterval(()=>fetch('/rssi').then(r=>r.json()).then(d=>document.getElementById('r').textContent=d.latest),500)</script>";
  html += "</body></html>";
  server.send(200, "text/html", html);
}

void handleNotFound() {
  server.send(404, "text/plain", "Not found. Try /rssi");
}

// ─── Setup ───────────────────────────────────────────────────

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n\n=== ESP32 WiFi Motion Detector (No Sensors) ===");
  Serial.println("Connecting to hotspot: " + String(WIFI_SSID));

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 40) {
    delay(500);
    Serial.print(".");
    attempts++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    bootTime = millis();
    Serial.println("\n\n[OK] Connected!");
    Serial.println("     IP address : " + WiFi.localIP().toString());
    Serial.println("     SSID       : " + String(WiFi.SSID()));
    Serial.println("     Channel    : " + String(WiFi.channel()));
    Serial.println("     RSSI now   : " + String(WiFi.RSSI()) + " dBm");
    Serial.println("\n--- Now run on your laptop: ---");
    Serial.println("    python monitor.py --ip " + WiFi.localIP().toString());
    Serial.println("--------------------------------\n");
  } else {
    Serial.println("\n[FAIL] Could not connect. Check SSID / password.");
    Serial.println("Restarting in 5 seconds...");
    delay(5000);
    ESP.restart();
  }

  // Register HTTP routes
  server.on("/",     handleRoot);
  server.on("/rssi", handleRSSI);
  server.onNotFound(handleNotFound);
  server.begin();
  Serial.println("[HTTP] Server listening on port 80");

  // Pre-fill buffer so Python has data immediately
  for (int i = 0; i < BUFFER_SIZE; i++) {
    rssiBuffer[i] = WiFi.RSSI();
  }
  sampleCount = BUFFER_SIZE;
}

// ─── Main Loop ───────────────────────────────────────────────

void loop() {
  server.handleClient();

  unsigned long now = millis();
  if (now - lastSampleTime >= SAMPLE_INTERVAL_MS) {
    lastSampleTime = now;
    sampleRSSI();
  }
}
