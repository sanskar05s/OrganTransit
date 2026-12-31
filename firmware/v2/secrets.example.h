// Copy to secrets.h locally and fill placeholders; secrets.h is ignored by Git.
#ifndef ORGANTRANSIT_V2_SECRETS_EXAMPLE_H
#define ORGANTRANSIT_V2_SECRETS_EXAMPLE_H

#define WIFI_SSID "REPLACE_WIFI_SSID"
#define WIFI_PASSWORD "REPLACE_WIFI_PASSWORD"
#define BLYNK_TEMPLATE_ID "REPLACE_TEMPLATE_ID"
#define BLYNK_TEMPLATE_NAME "OrganTransit"
#define BLYNK_AUTH_TOKEN "REPLACE_BLYNK_AUTH_TOKEN"
#define BLYNK_SERVER "blynk.cloud"
#define DEVICE_PROFILE_SLUG "bench"

// #define BENCH_INSECURE_TLS  // bench only, trusted network, disposable token
// Warning: this disables TLS certificate verification; use only on a trusted bench network.

#endif
