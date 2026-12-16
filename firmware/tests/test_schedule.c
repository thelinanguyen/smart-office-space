#include <assert.h>
#include <stdio.h>
#include "communication/schedule.h"

static void check_minute(enum mode mode)
{
    struct schedule s;
    unsigned raw = 0, states = 0, beats = 0;
    schedule_start(&s, mode, 1234);
    for (int64_t now = 1234; now < s.end; now += 10) {
        unsigned a = schedule_next(&s, now, OCCUPIED, SENSOR_OK);
        raw += !!(a & SEND_RAW);
        states += !!(a & SEND_STATE);
        beats += !!(a & SEND_BEAT);
        assert(!(a & SEND_FAULT));
    }
    assert(raw == (mode == EVENTS ? 0 : 300));
    assert(states == (mode == PERIODIC ? 0 : 1));
    assert(beats == (mode == PERIODIC ? 0 : 5));
}

int main(void)
{
    check_minute(EVENTS);
    check_minute(PERIODIC);
    check_minute(COMPARE);

    struct schedule s;
    schedule_start(&s, COMPARE, 0);
    assert(schedule_next(&s, 0, CHECKING, SENSOR_OK) == (SEND_RAW | SEND_STATE));
    assert(schedule_next(&s, 100, OCCUPIED, SENSOR_OK) == SEND_STATE);
    assert(schedule_next(&s, 200, OCCUPIED, SENSOR_FAILED) == (SEND_RAW | SEND_FAULT));
    assert(schedule_next(&s, 350, OCCUPIED, SENSOR_OK) == SEND_FAULT);
    /* Delayed acknowledgements skip expired slots, with no catch-up burst. */
    assert(schedule_next(&s, 20500, OCCUPIED, SENSOR_OK) == (SEND_RAW | SEND_BEAT));
    assert(schedule_next(&s, 20501, OCCUPIED, SENSOR_OK) == 0);
    assert(s.next_raw == 20600 && s.next_beat == 30000);

    schedule_start(&s, EVENTS, 21000);
    assert(schedule_next(&s, 21000, OCCUPIED, SENSOR_OK) == SEND_STATE);
    puts("Telemetry scheduling tests passed");
    return 0;
}
