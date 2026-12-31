# OrganTransit firmware v2

This is the new ESP32 firmware. Firmware v1 remains unchanged. The board samples locally and uploads valid sensor fields in one Blynk batch request every 5 seconds. V8/V9 downlink uses the Blynk SSL library connection.

**OrganTransit is an educational prototype. It runs on bench sensors and synthetic data. It must never be used for a real organ transport, for clinical decisions, or for any life-critical reliance. The Blynk Terms of Service list life-support applications, devices and systems as unauthorised uses.**

## Hardware and pins

| Part | Interface / ESP32 pins |
|---|---|
| ESP32 DevKit V1 | Wi-Fi; USB is only needed to flash and view serial output |
| DHT22 | data GPIO 4 |
| MPU6050 | I2C SDA GPIO 21, SCL GPIO 22, address `0x68` |
| NEO-6M GPS | UART2, module TX → ESP32 RX GPIO 16; module RX → ESP32 TX GPIO 17; 9600 baud |
| LDR divider | ADC GPIO 34 |
| Active buzzer | GPIO 25 |
| On-board alert LED | GPIO 2 |

## Blynk datastreams

V0 temperature, V1 humidity, V2/V3/V4 acceleration X/Y/Z, V5/V6 latitude/longitude, V7 LDR, V8 system control (cloud to device), V9 mode (cloud to device), V10 tilt, V11 peak acceleration magnitude, V12 GPS-valid flag, V13 GPS speed in km/h, V14 sensor-status bitmask, V15 firmware version (`200` = 2.0.0), V16 upload-attempt sequence. One batch update carries every currently valid field; missing sensor values are omitted. V12, V14, V15 and V16 are always sent.

Mode values remain 0 cold (2–8 °C), 1 perfusion (20–37 °C), 2 demo (25–30 °C). Shock threshold remains 1.5 g, tilt threshold 45°, and the LDR open threshold 2000 ADC.

## Prepare and flash

1. Copy `secrets.example.h` to `secrets.h` in this folder and fill the local Wi-Fi and Blynk settings. Never commit or share `secrets.h`.
2. A verified TLS build also needs `certs.h`, created from `certs.example.h` only after the root certificate has been independently verified. The example intentionally fails compilation until replaced.
3. Install the ESP32 board core and the Blynk, DHT sensor, Adafruit Unified Sensor, and TinyGPSPlus Arduino libraries. `Wire`, `WiFi`, `HTTPClient`, and `WiFiClientSecure` come from the ESP32 core.
4. Open `v2.ino` in Arduino IDE, select **ESP32 DevKit V1**, select the connected COM port, then Verify and Upload. Connect a serial monitor at 115200 baud. The firmware does not print credentials.

For the authorized bench run only, add `#define BENCH_INSECURE_TLS` to the local `secrets.h`. Do not edit `v2.ino` for the bench build. That build disables certificate validation, prints a prominent boot warning, and is only for a trusted bench network. Remove the define from `secrets.h` before any normal build. Do not use this mode on an untrusted network.

The sketch uses `BlynkSimpleEsp32_SSL.h` and requests port 443. The installed library version and its certificate-validation configuration were not available for local verification; inspect the installed Blynk library before relying on its downlink TLS behavior. The separate HTTPS batch uploader uses `ROOT_CA_PEM` from `certs.h` unless the bench-only macro is enabled.

## Bench record

Record the Blynk Console message count immediately before and after a 10-minute run. Compare the increase with the 240-message upload-plus-poll baseline, then record controls, reconnects, retries, sensor readings, GPS validity, and connection stability. Verify a brief tap produces `peak_g` over 1.5 g even when the later snapshot axes are below the threshold. Do not upload firmware until it has been reviewed.
