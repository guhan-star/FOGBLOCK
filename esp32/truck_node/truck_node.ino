/*
 * FOGBLOCK - ESP32 (30-pin) Truck Node
 *
 * Pin Configuration:
 *   - GPS RX       : GPIO26 (UART2 RX -> GPS TX)
 *   - GPS TX       : GPIO27 (UART2 TX -> GPS RX)
 *   - MPU6050 I2C  : SDA = GPIO21, SCL = GPIO22
 *   - OLED I2C     : SDA = GPIO21, SCL = GPIO22 (SSD1306 128x64, addr 0x3C)
 *   - HC-SR04      : TRIG = GPIO5, ECHO = GPIO18
 *   - Red LED      : GPIO33
 *   - Yellow LED   : GPIO32
 *   - Green LED    : GPIO25
 *
 * Endpoint: POST http://192.168.1.3:5000/truck
 * Libraries: TinyGPSPlus, ArduinoJson, Adafruit_SSD1306, Adafruit_GFX
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <TinyGPSPlus.h>
#include <ArduinoJson.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <math.h>
#include "secrets.h"

const char* SERVER_URL = "http://192.168.1.3:5000/truck";

#define GPS_RX_PIN      26
#define GPS_TX_PIN      27
#define I2C_SDA_PIN     21
#define I2C_SCL_PIN     22
#define TRIG_PIN        5
#define ECHO_PIN        18
#define LED_RED_PIN     33
#define LED_YELLOW_PIN  32
#define LED_GREEN_PIN   25

#define MPU6050_ADDR    0x68
#define SCREEN_WIDTH    128
#define SCREEN_HEIGHT   64

const float TILT_WARNING_DEG     = 15.0f;
const float TILT_CRITICAL_DEG    = 30.0f;
const float OBSTACLE_WARNING_CM  = 100.0f;
const float OBSTACLE_CRITICAL_CM = 50.0f;

const unsigned long SENSOR_INTERVAL_MS     = 250;
const unsigned long HTTP_INTERVAL_MS       = 1500;
const unsigned long WIFI_RETRY_INTERVAL_MS = 5000;

TinyGPSPlus gps;
HardwareSerial gpsSerial(2);
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);
bool oledAvailable = false;

unsigned long lastSensorMs = 0;
unsigned long lastHttpMs = 0;
unsigned long lastWifiAttemptMs = 0;
unsigned long messageCounter = 0;

struct TruckTelemetry {
  uint32_t nodeId = 0;
  bool gpsFix = false;
  double latitude = 0.0;
  double longitude = 0.0;
  unsigned long gpsAgeMs = 0;
  uint32_t satellites = 0;
  float speedKmph = 0.0f;
  bool mpuAvailable = false;
  float roll = 0.0f;
  float pitch = 0.0f;
  float accelX = 0.0f;
  float accelY = 0.0f;
  float accelZ = 0.0f;
  float gyroX = 0.0f;
  float gyroY = 0.0f;
  float gyroZ = 0.0f;
  float distanceCm = -1.0f;
  bool tiltWarning = false;
  bool tiltCritical = false;
  bool obstacleWarning = false;
  bool obstacleCritical = false;
  String status = "NORMAL";
} telemetry;

uint32_t getChipNodeId() {
  uint64_t mac = ESP.getEfuseMac();
  return (uint32_t)(mac & 0xFFFFFFFF);
}

bool initMPU6050() {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x6B);
  Wire.write(0x00);
  return (Wire.endTransmission(true) == 0);
}

bool readMPU6050(TruckTelemetry &t) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) {
    t.mpuAvailable = false;
    return false;
  }
  uint8_t count = Wire.requestFrom((uint16_t)MPU6050_ADDR, (uint8_t)14, true);
  if (count < 14) {
    t.mpuAvailable = false;
    return false;
  }

  int16_t axRaw = (Wire.read() << 8) | Wire.read();
  int16_t ayRaw = (Wire.read() << 8) | Wire.read();
  int16_t azRaw = (Wire.read() << 8) | Wire.read();
  Wire.read(); Wire.read();
  int16_t gxRaw = (Wire.read() << 8) | Wire.read();
  int16_t gyRaw = (Wire.read() << 8) | Wire.read();
  int16_t gzRaw = (Wire.read() << 8) | Wire.read();

  t.mpuAvailable = true;
  t.accelX = axRaw / 16384.0f;
  t.accelY = ayRaw / 16384.0f;
  t.accelZ = azRaw / 16384.0f;
  t.gyroX  = gxRaw / 131.0f;
  t.gyroY  = gyRaw / 131.0f;
  t.gyroZ  = gzRaw / 131.0f;

  t.roll  = atan2f(t.accelY, sqrtf(t.accelX * t.accelX + t.accelZ * t.accelZ)) * 180.0f / PI;
  t.pitch = atan2f(-t.accelX, sqrtf(t.accelY * t.accelY + t.accelZ * t.accelZ)) * 180.0f / PI;
  return true;
}

float readUltrasonicCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  unsigned long duration = pulseIn(ECHO_PIN, HIGH, 30000UL);
  if (duration == 0) return -1.0f;
  return (duration * 0.0343f) / 2.0f;
}

void evaluateSafetyAndLEDs(TruckTelemetry &t) {
  float maxTilt = fmaxf(fabsf(t.roll), fabsf(t.pitch));
  t.tiltCritical = t.mpuAvailable && (maxTilt >= TILT_CRITICAL_DEG);
  t.tiltWarning  = t.mpuAvailable && (!t.tiltCritical) && (maxTilt >= TILT_WARNING_DEG);

  t.obstacleCritical = (t.distanceCm > 0.0f && t.distanceCm <= OBSTACLE_CRITICAL_CM);
  t.obstacleWarning  = (t.distanceCm > OBSTACLE_CRITICAL_CM && t.distanceCm <= OBSTACLE_WARNING_CM);

  if (t.tiltCritical || t.obstacleCritical) {
    t.status = "CRITICAL";
  } else if (t.tiltWarning || t.obstacleWarning) {
    t.status = "WARNING";
  } else {
    t.status = "NORMAL";
  }

  digitalWrite(LED_RED_PIN,    t.status == "CRITICAL" ? HIGH : LOW);
  digitalWrite(LED_YELLOW_PIN, t.status == "WARNING"  ? HIGH : LOW);
  digitalWrite(LED_GREEN_PIN,  t.status == "NORMAL"   ? HIGH : LOW);
}

void updateOLED(const TruckTelemetry &t) {
  if (!oledAvailable) return;
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.printf("FOGBLOCK  [%s]\n", t.status.c_str());
  display.printf("GPS: %s (%u sat)\n", t.gpsFix ? "FIX" : "NO FIX", t.satellites);
  display.printf("Spd: %.1f km/h\n", t.speedKmph);
  display.printf("Tilt R:%.1f P:%.1f\n", t.roll, t.pitch);
  if (t.distanceCm >= 0) {
    display.printf("Obs: %.1f cm\n", t.distanceCm);
  } else {
    display.println("Obs: N/A");
  }
  display.printf("WiFi: %s", WiFi.status() == WL_CONNECTED ? "OK" : "OFF");
  display.display();
}

void acquireSensors() {
  while (gpsSerial.available() > 0) {
    gps.encode(gpsSerial.read());
  }

  telemetry.gpsAgeMs = gps.location.age();
  telemetry.satellites = gps.satellites.isValid() ? gps.satellites.value() : 0;

  if (gps.location.isValid() && telemetry.gpsAgeMs < 5000) {
    telemetry.gpsFix = true;
    telemetry.latitude = gps.location.lat();
    telemetry.longitude = gps.location.lng();
  } else {
    telemetry.gpsFix = false;
    telemetry.latitude = 0.0;
    telemetry.longitude = 0.0;
  }

  telemetry.speedKmph = gps.speed.isValid() ? (float)gps.speed.kmph() : 0.0f;
  telemetry.distanceCm = readUltrasonicCm();
  readMPU6050(telemetry);
  evaluateSafetyAndLEDs(telemetry);
  updateOLED(telemetry);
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

  messageCounter++;
  StaticJsonDocument<640> doc;
  doc["type"] = "TRUCK_DATA";
  doc["node_id"] = telemetry.nodeId;
  doc["message_number"] = messageCounter;
  doc["gps_fix"] = telemetry.gpsFix;
  if (telemetry.gpsFix) {
    doc["latitude"] = serialized(String(telemetry.latitude, 6));
    doc["longitude"] = serialized(String(telemetry.longitude, 6));
  } else {
    doc["latitude"] = nullptr;
    doc["longitude"] = nullptr;
  }
  doc["gps_age_ms"] = telemetry.gpsAgeMs;
  doc["satellites"] = telemetry.satellites;
  doc["speed_kmph"] = serialized(String(telemetry.speedKmph, 2));
  doc["mpu_available"] = telemetry.mpuAvailable;
  doc["roll"] = serialized(String(telemetry.roll, 2));
  doc["pitch"] = serialized(String(telemetry.pitch, 2));
  doc["accel_x"] = serialized(String(telemetry.accelX, 3));
  doc["accel_y"] = serialized(String(telemetry.accelY, 3));
  doc["accel_z"] = serialized(String(telemetry.accelZ, 3));
  doc["gyro_x"] = serialized(String(telemetry.gyroX, 2));
  doc["gyro_y"] = serialized(String(telemetry.gyroY, 2));
  doc["gyro_z"] = serialized(String(telemetry.gyroZ, 2));
  if (telemetry.distanceCm >= 0.0f) {
    doc["distance_cm"] = serialized(String(telemetry.distanceCm, 1));
  } else {
    doc["distance_cm"] = nullptr;
  }
  doc["tilt_warning"] = telemetry.tiltWarning;
  doc["tilt_critical"] = telemetry.tiltCritical;
  doc["obstacle_warning"] = telemetry.obstacleWarning;
  doc["obstacle_critical"] = telemetry.obstacleCritical;

  String payload;
  serializeJson(doc, payload);

  HTTPClient http;
  http.setTimeout(3000);
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  if (strlen(API_TOKEN) > 0) http.addHeader("X-API-Key", API_TOKEN);
  int code = http.POST(payload);
  Serial.printf("[HTTP] POST /truck -> %d\n", code);
  http.end();
}

void setup() {
  Serial.begin(115200);
  telemetry.nodeId = getChipNodeId();

  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(LED_RED_PIN, OUTPUT);
  pinMode(LED_YELLOW_PIN, OUTPUT);
  pinMode(LED_GREEN_PIN, OUTPUT);
  digitalWrite(LED_GREEN_PIN, HIGH);

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  oledAvailable = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  telemetry.mpuAvailable = initMPU6050();

  gpsSerial.begin(9600, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  ensureWiFiConnected();
}

void loop() {
  unsigned long now = millis();
  if (now - lastSensorMs >= SENSOR_INTERVAL_MS) {
    lastSensorMs = now;
    acquireSensors();
  }
  ensureWiFiConnected();
  if (now - lastHttpMs >= HTTP_INTERVAL_MS) {
    lastHttpMs = now;
    transmitTelemetry();
  }
}
