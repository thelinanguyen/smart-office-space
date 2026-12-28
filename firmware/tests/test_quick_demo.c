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

static void check_timers(void)
{
    /* Same binary format as gateway/timers.py. Invalid frames change nothing. */
    const uint8_t normal[] = {2, 88, 1, 44, 0};
    struct demo_timers config = {0};
    assert(parse_timers(normal, sizeof(normal), &config));
    assert(config.vacancy_s == 600 && config.green_s == 300 && !config.return_on_vacancy);
    assert(!parse_timers(normal, 4, &config));
    const uint8_t invalid[][5] = {
        {0, 4, 0, 60, 1}, {14, 17, 0, 60, 0}, {0, 20, 0, 0, 1},
        {0, 20, 14, 17, 0}, {0, 20, 0, 60, 2},
    };
    for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); i++) {
        assert(!parse_timers(invalid[i], TIMER_BYTES, &config));
    }

    detector = (struct occupancy){.timers = config};
    test = (struct indicator_test){.mode = AUTOMATIC, .timers = config};
    for (int i = 0; i < MEDIAN_SAMPLES; i++) {
        sample(0, 500);
    }
    for (int t = 0; t < 600000; t += SAMPLE_INTERVAL_MS) {
        assert(detector.state != VACANT);
        sample(0, 500);
    }
    assert(detector.state == VACANT && detector.quiet_ms == 600000);
    indicator_button(&test, true, now);
    indicator_button(&test, false, now + 50);
    assert(indicator_output(&test, VACANT, SENSOR_OK, now + 300049) == GREEN);
    assert(test.mode == GREEN);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 300050) == RED);
    assert(test.mode == AUTOMATIC);

    const uint8_t custom[] = {0, 5, 0, 9, 1};
    assert(parse_timers(custom, sizeof(custom), &config));
    detector = (struct occupancy){.timers = config};
    test.timers = config;
    indicator_select(&test, GREEN, now);
    for (int i = 0; i < MEDIAN_SAMPLES + 5000 / SAMPLE_INTERVAL_MS - 1; i++) {
        assert(sample(0, 500) == GREEN && test.mode == GREEN);
    }
    assert(sample(0, 500) == GREEN && detector.state == VACANT);
    assert(detector.quiet_ms == 5000 && test.mode == AUTOMATIC);
    /* Existing vacancy at BOOT is not a new confirmation. If the detector
     * was already counting quiet time, don't make it count a second time. */
    indicator_select(&test, GREEN, now);
    assert(indicator_output(&test, VACANT, SENSOR_OK, now + 200) == GREEN);
    assert(test.mode == GREEN);
    assert(indicator_output(&test, POSSIBLY_VACANT, SENSOR_OK, now + 400) == GREEN);
    assert(indicator_output(&test, VACANT, SENSOR_OK, now + 600) == GREEN);
    assert(test.mode == AUTOMATIC);
    indicator_select(&test, GREEN, now);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 8999) == GREEN);
    assert(indicator_output(&test, OCCUPIED, SENSOR_OK, now + 9000) == RED);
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
    check_timers();
    puts("Quick demo indicator and occupancy tests passed");
}
