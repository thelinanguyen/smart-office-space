/* Compile with -DPOD_QUICK_DEMO=1 alongside the detector. */
#include <assert.h>
#include <stdio.h>
#include "indicator.h"

static struct occupancy detector;
static struct indicator_test test = { .mode = AUTOMATIC };
static int64_t now;

static enum indicator sample(int pir, int mm)
{
    now += SAMPLE_INTERVAL_MS;
    occupancy_update(&detector, now, pir, mm);
    return indicator_output(&test, detector.state, detector.health, now);
}

int main(void)
{
    for (int i = 0; i < 30; i++) {
        sample(1, i < 15 ? 500 : 400);
    }
    assert(detector.state == OCCUPIED && detector.health == SENSOR_OK);
    indicator_button(&test, true, now);
    indicator_button(&test, false, now + 100);
    assert(sample(1, 400) == GREEN);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);

    /* A new movement delays confirmation without changing the setup light. */
    for (int t = 0; t < 10000; t += SAMPLE_INTERVAL_MS) {
        assert(sample(0, 400) == GREEN);
    }
    assert(sample(1, 400) == GREEN);
    for (int t = 0; t < 20000; t += SAMPLE_INTERVAL_MS) {
        assert(sample(0, 400) == GREEN);
        assert(detector.state != VACANT && test.mode == GREEN);
    }
    assert(sample(0, 400) == GREEN);
    assert(detector.state == VACANT && detector.quiet_ms == 20000);
    assert(test.mode == AUTOMATIC);

    /* Walking back in must not require another button press. */
    assert(sample(1, 400) == YELLOW);
    for (int i = 0; i < 10; i++) {
        sample(1, i < 5 ? 400 : 500);
    }
    assert(sample(1, 500) == RED);
    indicator_select(&test, GREEN, now);
    assert(sample(-1, 500) != GREEN);
    assert(test.mode == AUTOMATIC);

    /* If the operator never leaves, the override must still end. */
    indicator_select(&test, GREEN, now);
    for (int t = SAMPLE_INTERVAL_MS; t < 60000; t += SAMPLE_INTERVAL_MS) {
        assert(sample(1, 500) == GREEN);
    }
    assert(sample(1, 500) == RED && test.mode == AUTOMATIC);
    puts("Quick demo indicator and occupancy tests passed");
}
