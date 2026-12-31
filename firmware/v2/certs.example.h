// Copy to certs.h only after the blynk.cloud root CA has been verified.
#ifndef ORGANTRANSIT_V2_CERTS_EXAMPLE_H
#define ORGANTRANSIT_V2_CERTS_EXAMPLE_H

#error "Replace this placeholder with a reviewed ROOT_CA_PEM before a verified TLS build"
#define ROOT_CA_PEM R"PEM(REPLACE_WITH_VERIFIED_ROOT_CA_PEM)PEM"

#endif
