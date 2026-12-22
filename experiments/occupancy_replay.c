/*
 * Replay one recording through the firmware detector on the laptop.
 * sensor_trial.py compiles this program and sends one sample per line
 * on standard input, with four space-separated integers in this order:
 * uptime in milliseconds, PIR level, rising-edge flag and distance in mm.
 *
 * Each output row contains five comma-separated values: the PIR-only,
 * ultrasonic-only and combined decisions, followed by the combined
 * detector's short- and medium-window distance spreads in millimetres.
 * Replay starts with empty history, so live and replayed decisions may differ.
 */
#include <inttypes.h>
#include <stdio.h>
#include "occupancy.h"

static struct occupancy combined, ultrasonic;

static const char *decision(const struct occupancy *d)
{
    if (d->health == SENSOR_OK && (d->state == OCCUPIED || d->state == VACANT)) {
        return state_names[d->state];
    }
    return "UNKNOWN";
}

int main(void)
{
    int64_t t, last_motion = -1, low_since = -1;
    int pir, rise, mm;
    while (scanf("%" SCNd64 " %d %d %d", &t, &pir, &rise, &mm) == 4) {
        int motion = pir >= 0 && rise ? 1 : pir;
        occupancy_update(&combined, t, motion, mm);
        occupancy_update(&ultrasonic, t, 0, mm);

        /* PIR-only reference: hold a detection for the same quiet period.
         * Do not assume an initially low signal means the chair is empty. */
        const char *pir_only = "UNKNOWN";
        if (motion < 0) {
            last_motion = low_since = -1;
        } else if (motion) {
            last_motion = t;
            low_since = -1;
            pir_only = "OCCUPIED";
        } else {
            if (low_since < 0) {
                low_since = t;
            }
            if (t - low_since >= VACANCY_TIME_MS) {
                pir_only = "VACANT";
            } else if (last_motion >= 0) {
                pir_only = "OCCUPIED";
            }
        }
        printf("%s,%s,%s,%d,%d\n", pir_only, decision(&ultrasonic),
               decision(&combined), combined.short_range_mm, combined.medium_range_mm);
    }
    return 0;
}
