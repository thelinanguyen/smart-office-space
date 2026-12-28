/* Only the isolated demo firmware accepts timer updates. */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define TIMER_TOPIC "control/pod-01/demo/timers"
#define TIMER_BYTES 5

struct demo_timers {
    uint16_t vacancy_s;
    uint16_t green_s;
    bool return_on_vacancy;
};

/* A zero-initialized detector and LED controller start with Quick Demo. */
static inline struct demo_timers demo_defaults(struct demo_timers t)
{
    return t.vacancy_s ? t : (struct demo_timers){20, 60, true};
}

static inline bool same_timers(struct demo_timers a, struct demo_timers b)
{
    return a.vacancy_s == b.vacancy_s && a.green_s == b.green_s &&
           a.return_on_vacancy == b.return_on_vacancy;
}

/* Two unsigned big-endian durations in seconds and a one-byte switch. */
static inline bool parse_timers(const uint8_t *p, size_t n, struct demo_timers *out)
{
    if (n != TIMER_BYTES || p[4] > 1) {
        return false;
    }
    unsigned vacancy = p[0] * 256U + p[1];
    unsigned green = p[2] * 256U + p[3];
    if (vacancy < 5 || vacancy > 3600 || green < 1 || green > 3600) {
        return false;
    }
    *out = (struct demo_timers){vacancy, green, p[4] != 0};
    return true;
}
