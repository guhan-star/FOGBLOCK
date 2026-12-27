/*
 * FOGBLOCK - ESP32 (38-pin) Roadside Node
 *
 * Pin Configuration:
 *   - DHT22 DATA            : GPIO14
 *   - LDR AO                : GPIO34
 *   - White LED             : GPIO25
 *   - Red system-working LED: GPIO26
 *
 * Endpoint: POST http://192.168.1.3:5000/roadside
 * Libraries: DHT sensor library (Adafruit), Adafruit Unified Sensor, ArduinoJson
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include <ArduinoJson.h>
#include <math.h>
#include "secrets.h"

const char* SERVER_URL = "http://192.168.1.3:5000/roadside";

#define DHT_PIN         14
#define DHT_TYPE        DHT22
#define LDR_PIN         34
#define WHITE_LED_PIN   25
#define RED_SYS_LED_PIN 26

const int LIGHT_DARK_THRESHOLD_PERCENT = 25;
const unsigned long SENSOR_INTERVAL_MS     = 2000;
const unsigned long HTTP_INTERVAL_MS       = 3000;
const unsigned long WIFI_RETRY_INTERVAL_MS = 5000;

DHT dht(DHT_PIN, DHT_TYPE);

unsigned long lastSensorMs = 0;
unsigned long lastHttpMs = 0;
unsigned long lastWifiAttemptMs = 0;

struct RoadsideTelemetry {
  uint32_t nodeId = 0;
  float temperatureC = NAN;
  float humidityPercent = NAN;
  int lightRaw = 0;
  int lightPercent = 0;
  bool dark = false;
  bool whiteLed = false;
} telemetry;

uint32_t getChipNodeId() {
  uint64_t mac = ESP.getEfuseMac();
  return (uint32_t)(mac & 0xFFFFFFFF);
}

void acquireSensorsAndControlLED() {
  telemetry.temperatureC = dht.readTemperature();
  telemetry.humidityPercent = dht.readHumidity();

  int raw = analogRead(LDR_PIN);
  telemetry.lightRaw = raw;
  telemetry.lightPercent = constrain(map(raw, 0, 4095, 0, 100), 0, 100);
  telemetry.dark = (telemetry.lightPercent < LIGHT_DARK_THRESHOLD_PERCENT);
  telemetry.whiteLed = telemetry.dark;

  digitalWrite(WHITE_LED_PIN, telemetry.whiteLed ? HIGH : LOW);
  digitalWrite(RED_SYS_LED_PIN, HIGH);
}

void ensureWiFiConnected() {
  if (WiFi.status() == WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - lastWifiAttemptMs < WIFI_RETRY_INTERVAL_MS) return;
  lastWifiAttemptMs = now;
  WiFi.disconnect(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void transmitTelemetry() {
  if (WiFi.status() != WL_CONNECTED) return;

  StaticJsonDocument<384> doc;
  doc["type"] = "ROADSIDE_DATA";
  doc["node_id"] = telemetry.nodeId;
  if (!isnan(telemetry.temperatureC)) doc["temperature_c"] = serialized(String(telemetry.temperatureC, 1));
  else doc["temperature_c"] = nullptr;

  if (!isnan(telemetry.humidityPercent)) doc["humidity_percent"] = serialized(String(telemetry.humidityPercent, 1));
  else doc["humidity_percent"] = nullptr;

  doc["light_raw"] = telemetry.lightRaw;
  doc["light_percent"] = telemetry.lightPercent;
  doc["dark"] = telemetry.dark;
  doc["white_led"] = telemetry.whiteLed;

  String payload;
  serializeJson(doc, payload);

  HTTPClient http;
  http.setTimeout(3000);
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  if (strlen(API_TOKEN) > 0) http.addHeader("X-API-Key", API_TOKEN);
  int code = http.POST(payload);
  Serial.printf("[HTTP] POST /roadside -> %d\n", code);
  http.end();
}

void setup() {
  Serial.begin(115200);
  telemetry.nodeId = getChipNodeId();

  pinMode(LDR_PIN, INPUT);
  pinMode(WHITE_LED_PIN, OUTPUT);
  pinMode(RED_SYS_LED_PIN, OUTPUT);
  digitalWrite(WHITE_LED_PIN, LOW);
  digitalWrite(RED_SYS_LED_PIN, HIGH);

  dht.begin();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  ensureWiFiConnected();
}

void loop() {
  unsigned long now = millis();
  if (now - lastSensorMs >= SENSOR_INTERVAL_MS) {
    lastSensorMs = now;
    acquireSensorsAndControlLED();
  }
  ensureWiFiConnected();
  if (now - lastHttpMs >= HTTP_INTERVAL_MS) {
    lastHttpMs = now;
    transmitTelemetry();
  }
}
