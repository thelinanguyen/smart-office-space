/*
 * Define the snapshot shared by the sensing loop and the MQTT publisher.
 * The loop calls telemetry_update() to copy the detector state and raw
 * readings together so they describe the same sampling instant.
 */

#pragma once
#include "../occupancy.h"

struct snapshot {
#ifdef POD_QUICK_DEMO
    struct demo_timers timers;
#endif
    enum occupancy_state state;
    enum sensor_health health;
    int64_t uptime_ms;
    int64_t quiet_ms;
    int pir;
    bool rise;
    int distance_mm;
    int error;
};

void telemetry_update(const struct occupancy *d, int64_t now_ms,
                      int pir, bool rise, int distance_mm, int error);
