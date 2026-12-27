#include <assert.h>
#include <stdio.h>
#include "indicator.h"

static void tap(struct indicator_test *test, int64_t now)
{
    indicator_button(test, true, now);
    indicator_button(test, false, now + 100);
}

int main(void)
{
    struct indicator_test test = { .mode = AUTOMATIC };

    assert(indicator_output(&test, WAITING, SENSOR_DEGRADED, 0) == YELLOW);
    assert(indicator_output(&test, VACANT, SENSOR_DEGRADED, 10) == YELLOW);
    assert(indicator_output(&test, VACANT, SENSOR_OK, 20) == GREEN);
    assert(indicator_output(&test, POSSIBLY_VACANT, SENSOR_OK, 30) == YELLOW);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, 40) == RED);

    /* A button release without a matching press must not start a test. */
    indicator_button(&test, false, 50);
    assert(test.mode == AUTOMATIC);
    tap(&test, 100);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, 300) == GREEN);
    tap(&test, 400);
    assert(indicator_output(&test, VACANT, SENSOR_OK, 600) == YELLOW);
    tap(&test, 700);
    assert(indicator_output(&test, CHECKING, SENSOR_OK, 900) == RED);
    tap(&test, 1000);
    assert(test.mode == AUTOMATIC);

    /* Cancel both with and without a render during the long press. */
    tap(&test, 1200);
    indicator_button(&test, true, 1400);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, 2399) == GREEN);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, 2400) == RED);
    indicator_button(&test, false, 2500);
    assert(test.mode == AUTOMATIC);
    tap(&test, 2600);
    indicator_button(&test, true, 2800);
    indicator_button(&test, false, 3900);
    assert(test.mode == AUTOMATIC);

    /* Every selection gets a fresh five minutes, even past 32-bit uptime. */
    int64_t now = (int64_t)UINT32_MAX - 1000;
    indicator_select(&test, RED, now);
    indicator_select(&test, GREEN, now + 500);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 300499) == GREEN);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 300500) == RED);
    assert(test.mode == AUTOMATIC);

    now = (now / 600 + 502) * 600;  /* Start of a later blink cycle. */
    tap(&test, now);
    assert(test.mode == GREEN);
    now += 600;
    assert(indicator_output(&test, VACANT, SENSOR_FAILED, now) == YELLOW);
    assert(indicator_output(&test, VACANT, SENSOR_FAILED, now + 300) == DARK);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 600) == RED);
    assert(test.mode == AUTOMATIC);
    puts("Indicator tests passed");
}
