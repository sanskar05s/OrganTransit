// OrganTransit firmware v2: batched HTTPS uplink and Blynk V8/V9 downlink.
// Educational prototype only. Never use for real transport or clinical reliance.
#include "secrets.h"
#include "config.h"
#ifndef BENCH_INSECURE_TLS
#include "certs.h"
#endif

#ifdef DEBUG
#define BLYNK_PRINT Serial
#endif
#include <BlynkSimpleEsp32_SSL.h>
#include <DHT.h>
#include <HTTPClient.h>
#include <TinyGPSPlus.h>
#include <Wire.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <algorithm>
#include <math.h>
#include <memory>
#include <stdarg.h>
#include <string.h>
#include <ctype.h>
#include "peak_window.h"

#define UPLOAD_INTERVAL_MS (UPLOAD_INTERVAL_S * 1000UL)

static constexpr uint8_t DHT_PIN = 4, LDR_PIN = 34, BUZZER_PIN = 25, LED_PIN = 2;
static constexpr uint8_t GPS_RX_PIN = 16, GPS_TX_PIN = 17;
static constexpr uint8_t MPU_ADDRESS = 0x68;
static constexpr uint32_t FW_VERSION = 200;

DHT dht(DHT_PIN, DHT22);
TinyGPSPlus gps;
HardwareSerial gpsSerial(2);
QueueHandle_t uploadQueue;
portMUX_TYPE uploadMux = portMUX_INITIALIZER_UNLOCKED;
volatile uint32_t uploadedThroughSample = 0;

PeakWindow peakWindow;

struct UploadSnapshot {
  uint32_t attempt;
  uint32_t peakThrough;
  uint8_t status;
  bool dhtOk, motionOk, gpsOk, ldrOk;
  bool speedOk;
  float temp, humidity, ax, ay, az, tilt, peakG, lat, lng, speed;
  int ldr;
};

volatile bool systemActive = true;
volatile uint8_t currentMode = 0;
float latestAx = 0, latestAy = 0, latestAz = 1, latestTilt = 0, latestPeak = 1;
bool motionOk = false;
uint32_t nextMotionAt = 0, nextUploadAt = 0;
uint32_t uploadSequence = 0;
uint32_t lastBeepAt = 0;
bool alarmActive = false, buzzerOn = false;

void debugf(const char *format, ...) {
#ifdef DEBUG
  va_list args;
  va_start(args, format);
  char message[192];
  vsnprintf(message, sizeof(message), format, args);
  va_end(args);
  Serial.print(message);
#else
  (void)format;
#endif
}

std::unique_ptr<WiFiClientSecure> makeSecureClient() {
  auto client = std::unique_ptr<WiFiClientSecure>(new WiFiClientSecure());
#ifdef BENCH_INSECURE_TLS
  client->setInsecure();
  client->setTimeout(5000);
#else
  client->setCACert(ROOT_CA_PEM);
  client->setTimeout(5000);
#endif
  return client;
}

void addMotionSample(uint32_t now) {
  Wire.beginTransmission(MPU_ADDRESS);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(MPU_ADDRESS, (uint8_t)6, (uint8_t)true) != 6) {
    motionOk = false;
    return;
  }
  uint8_t xHigh = Wire.read(); uint8_t xLow = Wire.read();
  uint8_t yHigh = Wire.read(); uint8_t yLow = Wire.read();
  uint8_t zHigh = Wire.read(); uint8_t zLow = Wire.read();
  int16_t rawX = (int16_t)((xHigh << 8) | xLow);
  int16_t rawY = (int16_t)((yHigh << 8) | yLow);
  int16_t rawZ = (int16_t)((zHigh << 8) | zLow);
  latestAx = rawX / 16384.0f;
  latestAy = rawY / 16384.0f;
  latestAz = rawZ / 16384.0f;
  latestTilt = max(fabsf(atan2f(latestAx, sqrtf(latestAy * latestAy + latestAz * latestAz)) * 180.0f / PI),
                   fabsf(atan2f(latestAy, sqrtf(latestAx * latestAx + latestAz * latestAz)) * 180.0f / PI));
  latestPeak = sqrtf(latestAx * latestAx + latestAy * latestAy + latestAz * latestAz);
  motionOk = isfinite(latestPeak) && isfinite(latestTilt);
  if (!motionOk) return;
  peakWindow.add(now, latestPeak);
}

float currentPeak(uint32_t now, uint32_t &through) {
  return peakWindow.current(now, PEAK_WINDOW_MAX_S * 1000UL, through);
}

void markPeakUploaded(uint32_t through) {
  peakWindow.markUploaded(through);
}

String encode(const String &value) {
  const char *hex = "0123456789ABCDEF";
  String out;
  for (size_t i = 0; i < value.length(); i++) {
    uint8_t c = (uint8_t)value[i];
    if (isalnum(c) || c == '-' || c == '_' || c == '.' || c == '~') out += (char)c;
    else { out += '%'; out += hex[c >> 4]; out += hex[c & 15]; }
  }
  return out;
}

void appendValue(String &query, const char *pin, double value, uint8_t precision = 3) {
  if (query.length()) query += '&';
  query += pin;
  query += '=';
  query += String(value, precision);
}

bool sendBatch(const UploadSnapshot &item) {
  uint32_t startedAt = millis();
  if (WiFi.status() != WL_CONNECTED) {
    debugf("upload failed: Wi-Fi unavailable; duration=%lu ms; heap=%u bytes\n", (unsigned long)(millis() - startedAt), (unsigned)ESP.getFreeHeap());
    return false;
  }
  auto secure = makeSecureClient();
  HTTPClient http;
  http.setTimeout(5000);
  String url = String("https://") + BLYNK_SERVER + "/external/api/batch/update?token=" + encode(BLYNK_AUTH_TOKEN);
  String query;
  if (item.dhtOk) { appendValue(query, "v0", item.temp, 2); appendValue(query, "v1", item.humidity, 1); }
  if (item.motionOk) {
    appendValue(query, "v2", item.ax, 3); appendValue(query, "v3", item.ay, 3); appendValue(query, "v4", item.az, 3);
    appendValue(query, "v10", item.tilt, 2); appendValue(query, "v11", item.peakG, 3);
  }
  if (item.gpsOk) {
    appendValue(query, "v5", item.lat, 6); appendValue(query, "v6", item.lng, 6);
    if (item.speedOk) appendValue(query, "v13", item.speed, 2);
  }
  if (item.ldrOk) appendValue(query, "v7", item.ldr, 0);
  appendValue(query, "v12", item.gpsOk ? 1 : 0, 0);
  appendValue(query, "v14", item.status, 0);
  appendValue(query, "v15", FW_VERSION, 0);
  appendValue(query, "v16", item.attempt, 0);
  url += '&';
  url += query;
  if (!http.begin(*secure, url)) {
    debugf("upload failed: begin; duration=%lu ms; heap=%u bytes\n", (unsigned long)(millis() - startedAt), (unsigned)ESP.getFreeHeap());
    return false;
  }
  int code = http.GET();
  http.end();
  bool success = code == 200;
  debugf("upload %s; duration=%lu ms; heap=%u bytes\n", success ? "ok" : "failed",
         (unsigned long)(millis() - startedAt), (unsigned)ESP.getFreeHeap());
  return success;
}

void uploadTask(void *) {
  UploadSnapshot item;
  for (;;) {
    if (xQueueReceive(uploadQueue, &item, portMAX_DELAY) == pdTRUE && sendBatch(item)) {
      portENTER_CRITICAL(&uploadMux);
      uint32_t uploadedSnapshot = uploadedThroughSample;
      uploadedThroughSample = std::max<uint32_t>(uploadedSnapshot, item.peakThrough);
      portEXIT_CRITICAL(&uploadMux);
    }
  }
}

void blynkTask(void *) {
  uint32_t nextWifiAttempt = millis() + 15000UL, wifiDelay = 1000;
  uint32_t nextBlynkAttempt = 0, blynkDelay = 1000;
  for (;;) {
    uint32_t now = millis();
    if (WiFi.status() != WL_CONNECTED) {
      if ((int32_t)(now - nextWifiAttempt) >= 0) {
        WiFi.reconnect();
        nextWifiAttempt = now + wifiDelay;
        wifiDelay = std::min<uint32_t>(wifiDelay * 2, 30000UL);
      }
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    wifiDelay = 1000;
    if (!Blynk.connected()) {
      if ((int32_t)(now - nextBlynkAttempt) >= 0) {
        Blynk.connect(1000);
        nextBlynkAttempt = millis() + blynkDelay;
        blynkDelay = std::min<uint32_t>(blynkDelay * 2, 30000UL);
      }
    } else {
      blynkDelay = 1000;
      Blynk.run();
    }
    vTaskDelay(pdMS_TO_TICKS(1));
  }
}

void applyControl(bool systemOn, uint8_t mode) {
  systemActive = systemOn;
  currentMode = mode <= 2 ? mode : 0;
  if (!systemActive) {
    alarmActive = false;
    buzzerOn = false;
    digitalWrite(LED_PIN, LOW);
    digitalWrite(BUZZER_PIN, LOW);
  }
}

BLYNK_WRITE(V8) { applyControl(param.asInt() == 1, currentMode); }
BLYNK_WRITE(V9) { applyControl(systemActive, (uint8_t)param.asInt()); }
BLYNK_CONNECTED() { Blynk.syncVirtual(V8); Blynk.syncVirtual(V9); }

void beginUpload(uint32_t now) {
  UploadSnapshot item{};
  item.attempt = ++uploadSequence;
  item.peakThrough = clearedThrough;
  item.dhtOk = false;
  float temp = dht.readTemperature(), humidity = dht.readHumidity();
  item.dhtOk = isfinite(temp) && isfinite(humidity) && humidity >= 0 && humidity <= 100;
  item.temp = temp; item.humidity = humidity;
  item.motionOk = motionOk;
  item.ax = latestAx; item.ay = latestAy; item.az = latestAz; item.tilt = latestTilt;
  item.peakG = currentPeak(now, item.peakThrough);
  item.gpsOk = gps.location.isValid() && gps.location.age() < 5000;
  if (item.gpsOk) {
    item.lat = gps.location.lat(); item.lng = gps.location.lng();
    item.speedOk = gps.speed.isValid();
    if (item.speedOk) item.speed = gps.speed.kmph();
  }
  item.ldr = analogRead(LDR_PIN);
  item.ldrOk = item.ldr >= 0 && item.ldr <= 4095;
  item.status = (item.dhtOk ? 1 : 0) | (item.motionOk ? 2 : 0) | (item.gpsOk ? 4 : 0) | (item.ldrOk ? 8 : 0);
  static const float low[] = {2.0f, 20.0f, 25.0f};
  static const float high[] = {8.0f, 37.0f, 30.0f};
  alarmActive = (item.dhtOk && (item.temp < low[currentMode] || item.temp > high[currentMode]))
    || (item.motionOk && (item.peakG > 1.5f || item.tilt > 45.0f))
    || (item.ldrOk && item.ldr < 2000);
  if (uploadQueue) xQueueSend(uploadQueue, &item, 0);
}

void serviceAlarm(uint32_t now) {
  if (!systemActive || !alarmActive) {
    digitalWrite(LED_PIN, LOW);
    digitalWrite(BUZZER_PIN, LOW);
    buzzerOn = false;
    return;
  }
  digitalWrite(LED_PIN, HIGH);
  if ((uint32_t)(now - lastBeepAt) >= 200) {
    buzzerOn = !buzzerOn;
    digitalWrite(BUZZER_PIN, buzzerOn ? HIGH : LOW);
    lastBeepAt = now;
  }
}

void setup() {
  Serial.begin(115200);
#ifdef BENCH_INSECURE_TLS
  Serial.println("!!! BENCH_INSECURE_TLS: HTTPS CERTIFICATE VERIFICATION IS DISABLED. TRUSTED NETWORK ONLY. !!!");
#endif
  Serial.printf("OrganTransit v2 profile=%s; token set, length %u\n", DEVICE_PROFILE_SLUG, (unsigned)strlen(BLYNK_AUTH_TOKEN));
  pinMode(BUZZER_PIN, OUTPUT); pinMode(LED_PIN, OUTPUT);
  dht.begin();
  Wire.begin(21, 22);
  Wire.beginTransmission(MPU_ADDRESS); Wire.write(0x6B); Wire.write(0); Wire.endTransmission(true);
  gpsSerial.begin(9600, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Blynk.config(BLYNK_AUTH_TOKEN, BLYNK_SERVER, 443);
  uploadQueue = xQueueCreate(1, sizeof(UploadSnapshot));
  xTaskCreatePinnedToCore(uploadTask, "blynk-upload", 8192, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(blynkTask, "blynk-downlink", 8192, nullptr, 1, nullptr, 0);
  nextUploadAt = millis() + UPLOAD_INTERVAL_MS;
}

void loop() {
  uint32_t now = millis();
  while (gpsSerial.available()) {
    int byteValue = gpsSerial.read();
    if (systemActive) gps.encode(byteValue);
  }
  if (systemActive && (int32_t)(now - nextMotionAt) >= 0) {
    addMotionSample(now);
    nextMotionAt = now + 20;
  }
  uint32_t uploaded;
  portENTER_CRITICAL(&uploadMux); uploaded = uploadedThroughSample; portEXIT_CRITICAL(&uploadMux);
  if (uploaded > clearedThrough) markPeakUploaded(uploaded);

  if (systemActive && (int32_t)(now - nextUploadAt) >= 0) {
    beginUpload(now);
    nextUploadAt = now + UPLOAD_INTERVAL_MS;
  }
  serviceAlarm(now);
  yield();
}
