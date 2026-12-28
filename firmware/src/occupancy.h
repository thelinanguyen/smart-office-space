/*
 * Define the occupancy detector's input conventions, thresholds and states.
 * Each detector instance keeps its own reading history and quiet timer,
 * so firmware and offline tests can use the same interface.
 */

#ifndef SMART_POD_OCCUPANCY_H
#define SMART_POD_OCCUPANCY_H

#include <stdbool.h>
#include <stdint.h>
#ifdef POD_QUICK_DEMO
#include "demo_timers.h"
#endif

/* Motion uses the 5th to 95th percentile spread, in millimetres. */
#define SAMPLE_INTERVAL_MS 200
#define SHORT_WINDOW_MS 10000
#define MEDIUM_WINDOW_MS 180000
#define VACANCY_TIME_MS 600000
#define SHORT_MOTION_MM 20
#define MEDIUM_MOTION_MM 15
#define MIN_ECHO_MM 20
#define MAX_ECHO_MM 4000
#define MEDIAN_SAMPLES 5
/* Allow more jitter on distant echoes, without storing a chair position. */
#define JITTER_PERCENT 1
#define STABLE_RANGE_MM 12
#define MAX_SAMPLE_GAP_MS 3500
#define MIN_SAMPLES(ms) ((ms) / SAMPLE_INTERVAL_MS * 40 / 100)
#define MIN_SHORT_SAMPLES MIN_SAMPLES(SHORT_WINDOW_MS)

/* Reserve enough space to switch to normal timings without reallocating. */
#define WINDOW_CAPACITY (MEDIUM_WINDOW_MS / SAMPLE_INTERVAL_MS + 1)

enum sensor_health {
    SENSOR_DEGRADED, /* Also used while collecting initial readings. */
    SENSOR_OK,
    SENSOR_FAILED,
};

enum occupancy_state {
    WAITING,
    CHECKING,
    OCCUPIED,
    POSSIBLY_VACANT, /* Still occupied until the full quiet period passes. */
    VACANT,
};

extern const char *const state_names[];
extern const char *const health_names[];

struct occupancy {
#ifdef POD_QUICK_DEMO
    struct demo_timers timers;
#endif
    enum occupancy_state state;
    enum sensor_health health;
    int short_range_mm;
    int medium_range_mm;
    int64_t quiet_ms;

    int recent[MEDIAN_SAMPLES];
    int short_count;
    int recent_count;
    int64_t last_valid_ms;
    struct {
        uint32_t time_ms;
        int mm;
    } window[WINDOW_CAPACITY];
    int next;
    int count;
    bool pir_was_low;
    int64_t retrigger_until_ms;

    int64_t quiet_since_ms;
    int quiet_min_mm;
    int quiet_max_mm;
};

/* Start with a zero-initialized detector. PIR is 1 for a high level or
 * latched rising edge, 0 for low, negative on error. Use -1 for no echo.
 */
void occupancy_update(struct occupancy *detector, int64_t now_ms, int pir, int mm);

#endif
