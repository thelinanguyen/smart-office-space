#ifndef SMART_POD_INDICATOR_H
#define SMART_POD_INDICATOR_H

#include "occupancy.h"

enum indicator { GREEN, YELLOW, RED, DARK, AUTOMATIC };

#define LED_TEST_MS (5 * 60 * 1000)
#define LED_CANCEL_MS 1000

struct indicator_test {
#ifdef POD_QUICK_DEMO
    struct demo_timers timers;
    int64_t green_start_ms;
    bool saw_nonvacant;
#endif
    enum indicator mode;
    int64_t until_ms;
    int64_t pressed_ms;
    bool pressed;
};

static inline void indicator_select(struct indicator_test *test,
                                    enum indicator mode, int64_t now_ms)
{
    test->mode = mode;
    test->until_ms = mode == AUTOMATIC ? 0 : now_ms + LED_TEST_MS;
#ifdef POD_QUICK_DEMO
    if (mode == GREEN) {
        test->green_start_ms = now_ms;
        test->saw_nonvacant = false;
        test->until_ms = now_ms + demo_defaults(test->timers).green_s * 1000;
    }
#endif
    test->pressed = false;
}

static inline void indicator_tick(struct indicator_test *test, int64_t now_ms)
{
    if (test->pressed && now_ms - test->pressed_ms >= LED_CANCEL_MS) {
        indicator_select(test, AUTOMATIC, now_ms);
    } else if (now_ms >= test->until_ms) {
        test->mode = AUTOMATIC;
    }
}

/* Zephyr debounces BOOT. Advance only on release so a long press can
 * cancel the test without flashing another color first. */
static inline void indicator_button(struct indicator_test *test, bool down, int64_t now_ms)
{
    indicator_tick(test, now_ms);
    if (down) {
        test->pressed_ms = now_ms;
        test->pressed = true;
    } else if (test->pressed) {
        static const enum indicator next[] = {
            [AUTOMATIC] = GREEN, [GREEN] = YELLOW, [YELLOW] = RED, [RED] = AUTOMATIC,
        };
        indicator_select(test, next[test->mode], now_ms);
    }
}

static inline enum indicator indicator_output(struct indicator_test *test,
                                               enum occupancy_state state,
                                               enum sensor_health health, int64_t now_ms)
{
    if (health == SENSOR_FAILED) {
        indicator_select(test, AUTOMATIC, now_ms);
        return now_ms % 600 < 300 ? YELLOW : DARK;
    }
    indicator_tick(test, now_ms);
#ifdef POD_QUICK_DEMO
    /* A new vacancy ends setup immediately. An old VACANT reading at the
     * tap must stay valid for a full quiet interval before we trust it. */
    struct demo_timers timers = demo_defaults(test->timers);
    if (test->mode == GREEN && timers.return_on_vacancy) {
        if (state != VACANT) {
            test->saw_nonvacant = true;
        } else if (health == SENSOR_OK &&
                   (test->saw_nonvacant || now_ms - test->green_start_ms >= timers.vacancy_s * 1000)) {
            indicator_select(test, AUTOMATIC, now_ms);
        }
    }
#endif
    if (test->mode != AUTOMATIC) {
        return test->mode;
    }
    if (state == OCCUPIED) {
        return RED;
    }
    return state == VACANT && health == SENSOR_OK ? GREEN : YELLOW;
}

#endif
