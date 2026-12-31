# Complete System Hardware Architecture

## Overview

FOGBLOCK uses three devices connected to the same Wi-Fi router (**BSNL-GUHAN**, Gateway `192.168.1.1/24`):

1. **Truck Node — ESP32 (30-Pin):** Acquires NEO-6M GPS, MPU6050 IMU, and HC-SR04 ultrasonic data; drives local SSD1306 OLED and Red/Yellow/Green safety LEDs; posts JSON telemetry over Wi-Fi HTTP (`POST http://192.168.1.3:5000/truck`).
2. **Roadside Node — ESP32 (38-Pin):** Acquires DHT22 temperature/humidity and LDR ambient light; controls automatic White LED illumination and Red system LED; posts JSON telemetry over Wi-Fi HTTP (`POST http://192.168.1.3:5000/roadside`).
3. **Laptop Server (`192.168.1.3:5000`):** Runs the Flask + Socket.IO backend, SQLite database (`data/fogblock.db`), polygon/circular geofencing engine, 50m virtual road block manager, and real-time web dashboard.

> **Note:** There is no LoRa, no painlessMesh, and no third gateway ESP32 in the implemented firmware.

![System Architecture Diagram](./diagrams/system-architecture.svg)
