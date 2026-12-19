# OrganTransit ESP32 firmware

## Prepare and flash

1. Copy `secrets.example.h` to `secrets.h` in this sketch folder and replace the five placeholder values with the Wi-Fi and Blynk settings for your device. Keep `secrets.h` local; it is git-ignored.
2. Install the ESP32 board support and the Blynk, DHT sensor library (Adafruit), Adafruit Unified Sensor, and TinyGPSPlus libraries. `Wire` is part of the ESP32/Arduino core. The Adafruit MPU6050 and Adafruit Sensor include lines are commented out; the firmware uses raw I2C for the MPU6050, so the Adafruit MPU6050 driver is not used.
3. Open `v1.ino` in Arduino IDE, select the ESP32 DevKit V1 compatible ESP32 board and the connected serial port, then choose **Verify** to compile and **Upload** to flash. The current directory is named `firmware` while the sketch file is `v1.ino`; Arduino IDE requires the sketch directory and `.ino` basename to match. For IDE verification without renaming the repository file, use a temporary folder named `v1` containing copies of `v1.ino`, `secrets.h`, and any local dependencies.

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
