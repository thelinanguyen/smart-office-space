#pragma once
#include "../occupancy.h"

struct snapshot {
    enum occupancy_state state;
    enum sensor_health health;
    int64_t uptime_ms;
    int64_t quiet_ms;
};

void telemetry_update(const struct occupancy *d, int64_t now_ms);
