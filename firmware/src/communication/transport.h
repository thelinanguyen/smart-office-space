/*
 * Expose the MQTT session operations used by the telemetry thread.
 * The caller checks network readiness, connects to the broker, publishes
 * messages and closes the session before reconnecting.
 */

#pragma once
#include <stdbool.h>

/* Single client, one owning thread. The client ID must outlive the session. */
bool pod_network_ready(void);
int pod_connect(const char *id);
int pod_publish(const char *topic, const char *payload);
void pod_close(bool clean);
