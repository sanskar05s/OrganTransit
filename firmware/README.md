# OrganTransit ESP32 firmware

## Prepare and flash

1. Copy `secrets.example.h` to `secrets.h` in this sketch folder and replace the five placeholder values with the Wi-Fi and Blynk settings for your device. Keep `secrets.h` local; it is git-ignored.
2. Install the ESP32 board support and the Blynk, DHT sensor library (Adafruit), Adafruit Unified Sensor, and TinyGPSPlus libraries. `Wire` is part of the ESP32/Arduino core. The Adafruit MPU6050 and Adafruit Sensor include lines are commented out; the firmware uses raw I2C for the MPU6050, so the Adafruit MPU6050 driver is not used.
3. Open `v1/v1.ino` in Arduino IDE, select the ESP32 DevKit V1 compatible ESP32 board and the connected serial port, then choose **Verify** to compile and **Upload** to flash. The sketch directory `firmware/v1` matches the `.ino` basename `v1`, as required by Arduino IDE.

## Hardware map

| Device/function | Pin or interface |
|---|---|
| DHT22 data | GPIO 4 |
| MPU6050 | I2C via `Wire`, address `0x68`; sketch does not explicitly set SDA/SCL pins |
| NEO-6M GPS | UART2: ESP32 RX GPIO 16, TX GPIO 17; 9600 baud |
| LDR | GPIO 34 (ADC) |
| Active buzzer | GPIO 25 |
| Alert LED | GPIO 2 |

## Blynk virtual pins

| Pin | Data |
|---|---|
| V0 | Temperature (°C) |
| V1 | Humidity (%) |
| V2 | Acceleration X (g) |
| V3 | Acceleration Y (g) |
| V4 | Acceleration Z (g) |
| V5 | GPS latitude |
| V6 | GPS longitude |
| V7 | LDR ADC reading (0–4095) |
| V8 | System ON/OFF control |
| V9 | Temperature mode: 0 cold, 1 perfusion, 2 demo |
| V10 | Tilt angle (degrees) |

## Temperature modes and alert thresholds

| Mode | Temperature range |
|---|---|
| Cold storage (0) | 2–8°C |
| Perfusion (1) | 20–37°C |
| Demo (2) | 25–30°C |

Other firmware alert thresholds: acceleration magnitude greater than 1.5g, tilt angle greater than 45°, and LDR average below 2000 for box open. Sensor sampling is scheduled every 3 seconds; LDR takes three samples with a 2ms gap. The buzzer toggles every 200ms while an alert is active.

## Firmware v2 (Step 2.8)

`v2/v2.ino` is the new batch-uplink sketch; `v1/v1.ino` is retained unchanged. V2 uploads valid datastream fields as one HTTPS batch every 5 seconds, keeps V8/V9 for control, samples MPU6050 acceleration at 50 Hz, and reports GPS validity, GPS speed, sensor status, firmware version, and upload-attempt sequence. Polling is also configured for 5 seconds in the backend and must not be faster than the firmware upload interval.

**OrganTransit is an educational prototype. It runs on bench sensors and synthetic data. It must never be used for a real organ transport, for clinical decisions, or for any life-critical reliance. The Blynk Terms of Service list life-support applications, devices and systems as unauthorised uses.**

Use the pin table, setup and bench checklist in [v2/README.md](v2/README.md). Copy `v2/secrets.example.h` to a local `v2/secrets.h`. A verified TLS build also requires a locally created `v2/certs.h`; the committed certificate example intentionally fails compilation. `BENCH_INSECURE_TLS` is for the reviewed bench test on a trusted network only and emits a boot warning.
