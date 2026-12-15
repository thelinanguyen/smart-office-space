#include "occupancy.h"

_Static_assert(STABLE_RANGE_MM < MEDIUM_MOTION_MM && MEDIUM_MOTION_MM <= SHORT_MOTION_MM,
               "Keep the stability limit below both movement thresholds");
_Static_assert(SHORT_WINDOW_MS < MEDIUM_WINDOW_MS && MEDIUM_WINDOW_MS < VACANCY_TIME_MS,
               "Movement windows must fit inside the vacancy period");

static int median(const int *samples)
{
    int sorted[MEDIAN_SAMPLES];
    for (int i = 0; i < MEDIAN_SAMPLES; i++) {
        int j = i;
        while (j > 0 && sorted[j - 1] > samples[i]) {
            sorted[j] = sorted[j - 1];
            j--;
        }
        sorted[j] = samples[i];
    }
    return sorted[MEDIAN_SAMPLES / 2];
}

static int stability_limit(int mm)
{
    int jitter = mm * JITTER_PERCENT / 100;
    return jitter > STABLE_RANGE_MM ? jitter : STABLE_RANGE_MM;
}

/* Find a zero-based rank by counting readings at or below each midpoint.
 * This keeps the timestamped ring intact and uses constant stack space.
 */
static int ranked_value(const struct occupancy *d, uint32_t now, uint32_t window_ms,
                        int rank, int low, int high)
{
    while (low < high) {
        int mid = low + (high - low) / 2;
        int below = 0;
        for (int i = 0; i < d->count; i++) {
            if (now - d->window[i].time_ms <= window_ms && d->window[i].mm <= mid) {
                below++;
            }
        }
        if (below > rank) {
            high = mid;
        } else {
            low = mid + 1;
        }
    }
    return low;
}

static int percentile_range(struct occupancy *d, uint32_t now, uint32_t window_ms,
                            int current_mm)
{
    int low = current_mm;
    int high = current_mm;
    int n = 0;
    for (int i = 0; i < d->count; i++) {
        if (now - d->window[i].time_ms > window_ms) {
            continue;
        }
        int mm = d->window[i].mm;
        if (mm < low) {
            low = mm;
        }
        if (mm > high) {
            high = mm;
        }
        n++;
    }

    if (window_ms == SHORT_WINDOW_MS) {
        d->short_count = n;
    }
    /* The current sample is always included. Trim 5% from each tail. */
    int trim = n / 20;
    if (trim == 0) {
        return high - low;
    }
    return ranked_value(d, now, window_ms, n - 1 - trim, low, high) -
           ranked_value(d, now, window_ms, trim, low, high);
}

static bool detect_motion(struct occupancy *d, int64_t now_ms, int mm)
{
    /* Unsigned age comparisons work across a 32-bit uptime rollover.
     * A gap longer than MAX_SAMPLE_GAP_MS clears the ring.
     */
    uint32_t now = (uint32_t)now_ms;
    d->window[d->next].time_ms = now;
    d->window[d->next].mm = mm;
    d->next = (d->next + 1) % WINDOW_CAPACITY;
    if (d->count < WINDOW_CAPACITY) {
        d->count++;
    }

    d->short_range_mm = percentile_range(d, now, SHORT_WINDOW_MS, mm);
    d->medium_range_mm = percentile_range(d, now, MEDIUM_WINDOW_MS, mm);

    int oldest = d->count < WINDOW_CAPACITY ? 0 : d->next;
    bool has_history = now - d->window[oldest].time_ms >= SHORT_WINDOW_MS;
    int margin = stability_limit(mm) - STABLE_RANGE_MM;
    return d->short_range_mm >= SHORT_MOTION_MM + margin ||
           (has_history && d->medium_range_mm >= MEDIUM_MOTION_MM + margin) ||
           (now_ms <= d->retrigger_until_ms && d->short_range_mm > STABLE_RANGE_MM + margin);
}

static void reset_quiet(struct occupancy *d)
{
    if (d->state == POSSIBLY_VACANT) {
        d->state = OCCUPIED;
    }
    d->quiet_since_ms = -1;
    d->quiet_ms = 0;
}

static bool within_quiet_range(const struct occupancy *d, int mm)
{
    int limit = stability_limit(mm < d->quiet_min_mm ? mm : d->quiet_min_mm);
    return mm - d->quiet_min_mm <= limit && d->quiet_max_mm - mm <= limit;
}

static void update_quiet(struct occupancy *d, int64_t now_ms, int mm)
{
    /* Check the entire low period so slow drift cannot look like vacancy. */
    if (d->quiet_since_ms < 0 || !within_quiet_range(d, mm)) {
        reset_quiet(d);
        d->quiet_since_ms = now_ms;
        d->quiet_min_mm = mm;
        d->quiet_max_mm = mm;
    }
    if (mm < d->quiet_min_mm) {
        d->quiet_min_mm = mm;
    }
    if (mm > d->quiet_max_mm) {
        d->quiet_max_mm = mm;
    }
    d->quiet_ms = now_ms - d->quiet_since_ms;
}

void occupancy_update(struct occupancy *d, int64_t now_ms, int pir, int mm)
{
    bool waking = d->state == WAITING || d->state == VACANT;
    if (waking) {
        if (pir != 1) {
            return;
        }
        d->state = CHECKING;
        d->pir_was_low = false;
        d->retrigger_until_ms = -1;
    }

    if (pir == 1 && d->pir_was_low) {
        d->retrigger_until_ms = now_ms + SHORT_WINDOW_MS;
    }
    d->pir_was_low = pir == 0;

    /* Every session starts with PIR high. Only a subsequent low can
     * start the vacancy timer. A read error is never evidence of low.
     */
    if (pir != 0) {
        reset_quiet(d);
    }
    if (waking || now_ms - d->last_valid_ms > MAX_SAMPLE_GAP_MS) {
        reset_quiet(d);
        d->recent_count = 0;
        d->next = 0;
        d->count = 0;
        d->short_range_mm = 0;
        d->medium_range_mm = 0;
    }
    if (mm < MIN_ECHO_MM || mm > MAX_ECHO_MM) {
        return;
    }
    d->last_valid_ms = now_ms;

    /* Suppress an isolated bad echo before taking either range. */
    d->recent[d->recent_count++] = mm;
    if (d->recent_count < MEDIAN_SAMPLES) {
        return;
    }
    int filtered = median(d->recent);
    for (int i = 1; i < MEDIAN_SAMPLES; i++) {
        d->recent[i - 1] = d->recent[i];
    }
    d->recent_count--;

    bool motion = detect_motion(d, now_ms, filtered);
    if (motion) {
        d->state = OCCUPIED;
    }
    if (pir == 0) {
        /* Only fresh changes interrupt quiet time. Earlier movements can
         * remain in the medium window for several minutes after departure.
         */
        update_quiet(d, now_ms, filtered);
        /* Occasional missed echoes are fine, sparse data is not quiet. */
        if (d->quiet_ms >= SHORT_WINDOW_MS && d->short_count < MIN_SHORT_SAMPLES) {
            reset_quiet(d);
            return;
        }
        if (d->state == OCCUPIED && !motion && d->quiet_ms >= SHORT_WINDOW_MS) {
            d->state = POSSIBLY_VACANT;
        }
        /* The median can lag a new movement. Wait for
         * another echo if the newest reading is outside the quiet range.
         */
        if (d->quiet_ms >= VACANCY_TIME_MS && within_quiet_range(d, mm)) {
            d->state = VACANT;
        }
    }
}
