# FOGBLOCK — Smart Mine Haul Road Safety & Environmental Monitoring

**FOGBLOCK** is a real-time smart mine haul-road safety, virtual road-block, geofencing, and environmental monitoring platform built with **Flask + Socket.IO**, **SQLite**, **Leaflet + Leaflet.Draw + OpenStreetMap**, **Chart.js**, and two **ESP32** nodes over standard Wi-Fi HTTP.

---

## 1. System Architecture

1. **Truck Node — ESP32 (30-pin)**: NEO-6M GPS, MPU6050, HC-SR04, SSD1306 OLED, Red/Yellow/Green LEDs → `POST http://192.168.1.3:5000/truck`
2. **Roadside Node — ESP32 (38-pin)**: DHT22, LDR, White LED, Red system-working LED → `POST http://192.168.1.3:5000/roadside`
3. **Laptop Server — Flask + Socket.IO**: Listens on `0.0.0.0:5000`, persists telemetry in `data/fogblock.db`, runs polygon-based virtual block occupancy & geofence detection, and serves the real-time web dashboard at `http://localhost:5000` (LAN: `http://192.168.1.3:5000`).

---

## 2. Installation & Startup

```powershell
# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Start the Flask + Socket.IO server and web dashboard
python run.py
```

Open **http://localhost:5000** in your browser.

---

## 3. ESP32 Hardware Pinouts & Flashing

1. Copy `esp32/truck_node/secrets.h.example` → `esp32/truck_node/secrets.h` and set `WIFI_PASSWORD` for `BSNL-GUHAN`.
2. Copy `esp32/roadside_node/secrets.h.example` → `esp32/roadside_node/secrets.h` and set `WIFI_PASSWORD`.

### Truck Node (ESP32 30-pin)
- GPS RX: `GPIO26`, GPS TX: `GPIO27`
- MPU6050 & OLED I2C: `SDA=GPIO21`, `SCL=GPIO22`
- HC-SR04: `TRIG=GPIO5`, `ECHO=GPIO18`
- LEDs: `RED=GPIO33`, `YELLOW=GPIO32`, `GREEN=GPIO25`

### Roadside Node (ESP32 38-pin)
- DHT22 DATA: `GPIO14`
- LDR AO: `GPIO34`
- White LED: `GPIO25`
- Red system-working LED: `GPIO26`

---

## 4. Testing

```powershell
pytest tests/ -v
```
