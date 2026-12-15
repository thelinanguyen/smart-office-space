#include <assert.h>
#include <stdio.h>

#include "occupancy.h"

static struct occupancy detector;
static int64_t now;

static void sample(int pir, int mm)
{
    now += SAMPLE_INTERVAL_MS;
    occupancy_update(&detector, now, pir, mm);
}

static void repeat(int n, int pir, int mm)
{
    for (int i = 0; i < n; i++) {
        sample(pir, mm);
    }
}

static void wake(void)
{
    detector = (struct occupancy){0};
    assert(detector.state == WAITING);
    repeat(MEDIAN_SAMPLES, 1, 500);
    assert(detector.state == CHECKING);
}

static void occupy(void)
{
    wake();
    repeat(3, 1, 400);
    assert(detector.state == OCCUPIED);
}

static void test_empty_chair(void)
{
    wake();
    for (int elapsed = 0; elapsed < VACANCY_TIME_MS; elapsed += SAMPLE_INTERVAL_MS) {
        int mm = (elapsed / SAMPLE_INTERVAL_MS) % 2 ? 509 : 500;
        sample(0, elapsed == 10000 ? 1200 : mm);
        assert(detector.state == CHECKING);
        assert(detector.short_range_mm <= 9);
        assert(detector.medium_range_mm <= 9);
    }
    sample(0, 500);
    assert(detector.state == VACANT);
    sample(0, 400);
    assert(detector.state == VACANT);
    repeat(MEDIAN_SAMPLES, 1, 400);
    assert(detector.state == CHECKING);
    assert(detector.short_range_mm == 0 && detector.medium_range_mm == 0);
    assert(detector.quiet_ms == 0);
}

static void test_gradual_movement(void)
{
    /* Simulate a 100 mm posture change over four minutes and a 130 mm
     * change over two minutes. Neither trips the fast motion threshold.
     */
    for (int movement = 100; movement <= 130; movement += 30) {
        wake();
        int steps = (movement == 100 ? 240000 : 120000) / SAMPLE_INTERVAL_MS;
        for (int i = 0; i <= steps; i++) {
            sample(0, 500 + movement * i / steps);
            assert(detector.short_range_mm < SHORT_MOTION_MM);
        }
        assert(detector.medium_range_mm >= MEDIUM_MOTION_MM);
        assert(detector.state == OCCUPIED);
    }
}

static void test_percentiles(void)
{
    wake();
    repeat(60, 0, 500);
    /* Two adjacent bad echoes should not register as movement. */
    repeat(2, 0, 900);
    repeat(3, 0, 500);
    assert(detector.short_range_mm == 0 && detector.medium_range_mm == 0);
    assert(detector.state == CHECKING);

    repeat(10, 0, 520);
    assert(detector.short_range_mm == SHORT_MOTION_MM);
    assert(detector.state == OCCUPIED);
    repeat(SHORT_WINDOW_MS / SAMPLE_INTERVAL_MS + 2, 0, 520);
    assert(detector.short_range_mm == 0 && detector.medium_range_mm == 20);
    assert(detector.state == OCCUPIED);
    repeat(WINDOW_CAPACITY, 0, 520);
    assert(detector.medium_range_mm == 0);
    assert(detector.state == POSSIBLY_VACANT);
}

static void test_pir_retrigger(void)
{
    wake();
    repeat(4, 1, 514);
    assert(detector.state == CHECKING); /* A sustained high is a single pulse. */
    sample(0, 514);
    sample(1, 514);
    assert(detector.state == OCCUPIED);

    wake();
    sample(0, 500);
    sample(1, 500);
    assert(detector.state == CHECKING); /* A second pulse alone is insufficient. */
    repeat(60, 0, 500);
    repeat(20, 0, 514);
    assert(detector.state == CHECKING); /* The retrigger expired. */
}

static void test_moved_chair(void)
{
    occupy();
    repeat(WINDOW_CAPACITY, 0, 400);
    assert(detector.state == POSSIBLY_VACANT);
    repeat(3, 0, 830);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);
    /* A new stable position is as good as the original one. */
    repeat(VACANCY_TIME_MS / SAMPLE_INTERVAL_MS - 1, 0, 830);
    assert(detector.state == POSSIBLY_VACANT);
    sample(0, 830);
    assert(detector.state == VACANT);
}

static void test_sample_timing(void)
{
    /* Elapsed time, not the sample count, controls the windows.
     * Cross the 32-bit uptime boundary during this test.
     */
    now = (int64_t)UINT32_MAX - 20000;
    wake();
    for (int i = 0; i < 80; i++) {
        now += 300;
        sample(0, i < 40 ? 500 : 530);
    }
    assert(detector.short_range_mm == 0 && detector.medium_range_mm == 30);
    assert(detector.state == OCCUPIED);
    now += MAX_SAMPLE_GAP_MS;
    repeat(MEDIAN_SAMPLES, 0, 650);
    assert(detector.short_range_mm == 0 && detector.medium_range_mm == 0);
    assert(detector.quiet_ms == 0);
}

static void test_vacancy(void)
{
    occupy();
    int samples = VACANCY_TIME_MS / SAMPLE_INTERVAL_MS;
    repeat(samples + 1, 1, 400);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);
    repeat(samples, 0, 400);
    assert(detector.state == POSSIBLY_VACANT);
    sample(1, 400);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);
    repeat(samples, 0, 400);
    assert(detector.state == POSSIBLY_VACANT);
    sample(0, 400);
    assert(detector.state == VACANT);
    assert(detector.quiet_ms == VACANCY_TIME_MS);
}

static void test_drift_and_faults(void)
{
    occupy();
    repeat(1000, 0, 400);
    repeat(1000, 0, 406);
    repeat(1000, 0, 412);
    assert(detector.quiet_ms == VACANCY_TIME_MS - SAMPLE_INTERVAL_MS);
    sample(0, 413);
    assert(detector.state == POSSIBLY_VACANT);
    repeat(2, 0, 413);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);

    repeat(20, 0, 413);
    sample(-1, 413);
    assert(detector.quiet_ms == 0);
    repeat(20, 0, 413);
    sample(0, -1);
    assert(detector.short_range_mm == 1);
    repeat(MAX_SAMPLE_GAP_MS / SAMPLE_INTERVAL_MS + 1, 0, -1);
    assert(detector.quiet_ms == 0);
    now += VACANCY_TIME_MS;
    repeat(MEDIAN_SAMPLES, 0, 413);
    assert(detector.state == OCCUPIED && detector.quiet_ms == 0);
}

static void test_missing_echo_at_deadline(void)
{
    occupy();
    repeat(VACANCY_TIME_MS / SAMPLE_INTERVAL_MS, 0, 400);
    sample(0, -1);
    assert(detector.state == POSSIBLY_VACANT);
    sample(0, 400);
    assert(detector.state == VACANT);
}

static void test_distant_echoes(void)
{
    occupy();
    repeat(5, 1, 3625);
    int samples = VACANCY_TIME_MS / SAMPLE_INTERVAL_MS;
    for (int i = 0; i < samples; i++) {
        /* Simulate clusters of out-of-range pulses mixed with far echoes. */
        int mm = (i % 80 >= 70) ? 8120 : 3615 + (i % 32);
        sample(0, mm);
        assert(detector.state != VACANT);
    }
    sample(0, 3625);
    assert(detector.state == VACANT);
    assert(detector.medium_range_mm <= 31);
}

static void test_sparse_echoes(void)
{
    occupy();
    for (int i = 0; i < VACANCY_TIME_MS / SAMPLE_INTERVAL_MS + 100; i++) {
        sample(0, i % 10 == 0 ? 400 : 8120);
        assert(detector.state != VACANT);
    }
    repeat(100, 0, 400);
    repeat(25, 0, 8120);
    assert(detector.quiet_ms == 0 && detector.state == OCCUPIED);
}

static void test_no_arrival_and_sensor_loss(void)
{
    detector = (struct occupancy){0};
    sample(0, 500);
    assert(detector.state == CHECKING && detector.health == SENSOR_DEGRADED);
    repeat(MEDIAN_SAMPLES - 1, 0, 500);
    repeat(VACANCY_TIME_MS / SAMPLE_INTERVAL_MS - 1, 0, 500);
    assert(detector.state == CHECKING && detector.health == SENSOR_OK);
    sample(0, 500);
    assert(detector.state == VACANT && detector.health == SENSOR_OK);

    sample(0, -1);
    assert(detector.health == SENSOR_DEGRADED);
    repeat(MAX_SAMPLE_GAP_MS / SAMPLE_INTERVAL_MS, 0, -1);
    assert(detector.health == SENSOR_FAILED && detector.state == CHECKING);
    assert(detector.quiet_ms == 0);

    repeat(MEDIAN_SAMPLES + MIN_SHORT_SAMPLES, 0, 500);
    assert(detector.health == SENSOR_OK && detector.state == CHECKING);
    sample(-1, 500);
    assert(detector.health == SENSOR_FAILED && detector.quiet_ms == 0);
}

static void test_missing_sensor_at_boot(void)
{
    detector = (struct occupancy){0};
    repeat(VACANCY_TIME_MS / SAMPLE_INTERVAL_MS + 1, 0, -1);
    assert(detector.state == CHECKING && detector.health == SENSOR_FAILED);
    assert(detector.quiet_ms == 0);
}

int main(void)
{
    test_no_arrival_and_sensor_loss();
    test_missing_sensor_at_boot();
    test_empty_chair();
    test_gradual_movement();
    test_percentiles();
    test_pir_retrigger();
    test_moved_chair();
    test_sample_timing();
    test_vacancy();
    test_drift_and_faults();
    test_missing_echo_at_deadline();
    test_distant_echoes();
    test_sparse_echoes();
    puts("Occupancy tests passed");
    return 0;
}
