# FOGBLOCK – Hardware Documentation

This directory contains the complete hardware reference documentation, confirmed GPIO pinout tables, power distribution guidelines, electrical precautions, and vector circuit diagrams for the **FOGBLOCK Smart Mine Haul Road Safety Monitoring System**.

## Contents

1. [Truck Node Pin Configuration (ESP32 30-Pin)](./truck-node-pin-configuration.md)
2. [Roadside Node Pin Configuration (ESP32 38-Pin)](./roadside-node-pin-configuration.md)
3. [Power Supply & Protection Guidelines](./power-distribution.md)
4. [Complete System Hardware Architecture](./system-architecture.md)

## Vector Diagrams (`diagrams/`)

- [Truck Node Circuit Diagram](./diagrams/truck-node-circuit.svg)
- [Roadside Node Circuit Diagram](./diagrams/roadside-node-circuit.svg)
- [Power Distribution & Protection Diagram](./diagrams/power-distribution.svg)
- [System Hardware Architecture Diagram](./diagrams/system-architecture.svg)

## Physical Verification Checklist

Before powering on assembled hardware, physically verify:
1. **HC-SR04 ECHO**: Confirm a resistive voltage divider drops the 5V ECHO output to $\le 3.3\text{V}$ before `GPIO18`.
2. **LDR Module Supply**: Confirm the LDR module is powered from `3.3V` (not `5V`) so `AO` on `GPIO34` stays within `0–3.3V`.
3. **I2C Addresses**: Verify MPU6050 (`0x68` when `AD0=GND`) and SSD1306 OLED (`0x3C` typical, configurable) on the shared `GPIO21`/`GPIO22` bus.
4. **DHT22 Pull-Up**: Confirm whether your DHT22 has an onboard pull-up resistor or requires an external $10\text{k}\Omega$ resistor between `DATA` and `3.3V`.
5. **LED Resistors**: Confirm every status LED has an individual $330\Omega$ current-limiting resistor in series.
