# Truck Node – ESP32 (30-Pin) Pin Configuration

**Firmware:** `esp32/truck_node/truck_node.ino`  
**Endpoint:** `POST http://192.168.1.3:5000/truck`

## Confirmed Pin Mapping

| Component | Component Pin | ESP32 GPIO | Bus / Signal Type | Notes |
|---|---|---|---|---|
| GPS (NEO-6M) | TX | `GPIO 26 (RX2)` | UART2 (9600 baud) | GPS transmits to ESP32 RX2 |
| GPS (NEO-6M) | RX | `GPIO 27 (TX2)` | UART2 (9600 baud) | ESP32 TX2 transmits to GPS RX |
| MPU6050 IMU | SDA | `GPIO 21` | I2C Data | Shared I2C bus, addr `0x68` (verify `AD0` pin) |
| MPU6050 IMU | SCL | `GPIO 22` | I2C Clock | Shared I2C bus |
| OLED Display (SSD1306) | SDA | `GPIO 21` | I2C Data | Shared I2C bus, addr `0x3C` (configurable) |
| OLED Display (SSD1306) | SCL | `GPIO 22` | I2C Clock | Shared I2C bus |
| Ultrasonic HC-SR04 | TRIG | `GPIO 5` | Digital Output | 10 µs trigger pulse |
| Ultrasonic HC-SR04 | ECHO | `GPIO 18` | Digital Input (3.3V max) | **Requires 5V→3.3V voltage divider** |
| Red LED | Anode (+) | `GPIO 33` | Digital Output | Series `330 Ω` resistor; cathode to `GND` |
| Yellow LED | Anode (+) | `GPIO 32` | Digital Output | Series `330 Ω` resistor; cathode to `GND` |
| Green LED | Anode (+) | `GPIO 25` | Digital Output | Series `330 Ω` resistor; cathode to `GND` |

## Wiring & Electrical Notes

1. **Shared I2C Bus (`GPIO21` SDA, `GPIO22` SCL):** MPU6050 (`0x68`) and SSD1306 OLED (`0x3C`) share the same I2C bus. Verify module addresses physically if your board uses `0x69` (`AD0=VCC`) or `0x3D`.
2. **HC-SR04 Level Shifting:** HC-SR04 modules typically require `5V` on `VCC` and output a `5V` pulse on `ECHO`. **Never connect 5V ECHO directly to `GPIO18`.** Use a resistive voltage divider (e.g., `1 kΩ` from `ECHO` to `GPIO18`, `2 kΩ` from `GPIO18` to `GND` → `3.33V`).
3. **LED Current Limiting:** Connect each LED anode through its own `330 Ω` resistor to the assigned GPIO, and tie all cathodes to common `GND`.
4. **Common Ground:** Tie ESP32 `GND`, GPS `GND`, MPU6050 `GND`, OLED `GND`, HC-SR04 `GND`, and LED cathodes to a single common ground reference.

![Truck Node Circuit Diagram](./diagrams/truck-node-circuit.svg)
