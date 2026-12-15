#pragma once
#include <stdbool.h>

/* Single client, one owning thread. The client ID must outlive the session. */
bool pod_network_ready(void);
int pod_connect(const char *id);
int pod_publish(const char *topic, const char *payload);
void pod_close(bool clean);
