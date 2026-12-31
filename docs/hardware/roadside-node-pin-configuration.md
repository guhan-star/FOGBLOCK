# Roadside Node – ESP32 (38-Pin) Pin Configuration

**Firmware:** `esp32/roadside_node/roadside_node.ino`  
**Endpoint:** `POST http://192.168.1.3:5000/roadside`

## Confirmed Pin Mapping

| Component | Component Pin | ESP32 GPIO | Signal Type | Notes |
|---|---|---|---|---|
| DHT22 | DATA | `GPIO 14` | Digital 1-Wire | `10 kΩ` pull-up to `3.3V` for bare sensor |
| LDR Module | AO | `GPIO 34` | Analog Input (ADC1_CH6) | Input-only pin; ensure `AO <= 3.3V` |
| White LED | Anode (+) | `GPIO 25` | Digital Output | Series `330 Ω` resistor; cathode to `GND` |
| Red System LED | Anode (+) | `GPIO 26` | Digital Output | Series `330 Ω` resistor; cathode to `GND` |

## Wiring & Electrical Notes

1. **DHT22 Pull-Up Resistor:** Connect a `10 kΩ` pull-up resistor between `DHT22 DATA` (`GPIO14`) and `3.3V` when using a bare 4-pin DHT22 sensor. If using a 3-pin breakout module with an onboard pull-up resistor, an external resistor may not be required (verify physically).
2. **LDR Analog Voltage Safety:** `GPIO34` is an input-only ADC1 pin (`0–3.3V` safe range). Power the LDR module from `3.3V` and verify `AO` never exceeds `3.3V`.
3. **Status & Illumination LEDs:** Both the White LED (`GPIO25`) and Red System LED (`GPIO26`) must use individual `330 Ω` current-limiting resistors with cathodes connected to common `GND`.

![Roadside Node Circuit Diagram](./diagrams/roadside-node-circuit.svg)
