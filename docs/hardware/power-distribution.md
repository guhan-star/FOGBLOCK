# Power Supply, Grounding & Protection Guidelines

## Supply Rails

- **5V Rail (`USB / VIN / VBUS`):** Supplies the ESP32 regulator input and `5V`-rated modules such as the HC-SR04 ultrasonic sensor (`VCC`).
- **3.3V Rail (`ESP32 3V3`):** Supplies `3.3V`-compatible sensors (MPU6050, SSD1306 OLED, NEO-6M GPS `3.3V` variant, DHT22, and LDR module).
- **Common Ground (`GND`):** All `5V` and `3.3V` peripherals, voltage dividers, and LED cathodes must share a single low-impedance ground reference.

## Protection & Stabilization

1. **HC-SR04 ECHO Voltage Divider:** Drops `5V` `ECHO` logic to `<= 3.33V` before `GPIO18` (e.g., `R1 = 1 kΩ` series, `R2 = 2 kΩ` to `GND`).
2. **Power Stabilization Capacitors:** Place decoupling/bulk capacitors close to the ESP32 `VIN/3V3` and sensor power rails to suppress Wi-Fi TX current spikes. *Note: Specific capacitor values are not prescribed by existing firmware and should be verified against your physical power supply and module datasheets (observe `+`/`-` polarity on electrolytic capacitors).*
3. **Electrical Safety Rule:** Never connect a `5V` signal directly to any ESP32 GPIO (`3.3V` max). Always verify module `VCC` and logic-level compatibility before powering on.

![Power Distribution Diagram](./diagrams/power-distribution.svg)
