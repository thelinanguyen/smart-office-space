/*
 * Decide which messages are due for a given time and detector state.
 * The publisher uses the returned flags to send raw samples, state changes,
 * fault updates or heartbeats. Comparison mode runs both reporting schedules.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "../occupancy.h"

#define COMPARE_MS 60000
#define HEARTBEAT_MS 10000

enum mode { EVENTS, PERIODIC, COMPARE };
enum action {
    SEND_RAW = 1,
    SEND_STATE = 2,
    SEND_FAULT = 4,
    SEND_BEAT = 8,
};

struct schedule {
    enum mode mode;
    enum occupancy_state state;
    enum sensor_health health;
    int64_t next_raw;
    int64_t next_beat;
    int64_t end;
    bool initial;
};

static inline void schedule_start(struct schedule *s, enum mode mode, int64_t now)
{
    *s = (struct schedule){
        .mode = mode,
        .initial = true,
        .next_raw = now,
        .next_beat = now + HEARTBEAT_MS,
        .end = now + COMPARE_MS,
    };
}

/* Advance past missed deadlines without a burst of old readings. */
static inline bool due(int64_t *deadline, int64_t now, int interval)
{
    if (now < *deadline) {
        return false;
    }
    *deadline += (1 + (now - *deadline) / interval) * interval;
    return true;
}

static inline unsigned schedule_next(struct schedule *s, int64_t now,
                                     enum occupancy_state state, enum sensor_health health)
{
    unsigned actions = 0;
    if (s->mode != EVENTS && due(&s->next_raw, now, SAMPLE_INTERVAL_MS)) {
        actions |= SEND_RAW;
    }
    if (s->mode != PERIODIC) {
        if (s->initial || s->state != state) {
            actions |= SEND_STATE;
        }
        if (!s->initial && (s->health == SENSOR_FAILED) != (health == SENSOR_FAILED)) {
            actions |= SEND_FAULT;
        }
        if (due(&s->next_beat, now, HEARTBEAT_MS)) {
            actions |= SEND_BEAT;
        }
    }
    s->initial = false;
    s->state = state;
    s->health = health;
    return actions;
}
