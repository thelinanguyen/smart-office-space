#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/shell/shell.h>
#include <zephyr/sys/atomic.h>
#include "schedule.h"
#include <zephyr/kernel.h>
#include <zephyr/random/random.h>
#include "telemetry.h"
#include "transport.h"

#define PREFIX "pods/pod-01/"
static atomic_t requested = ATOMIC_INIT(EVENTS);
static atomic_t online;

struct totals {
    unsigned messages;
    unsigned bytes;
};

/* No backlog of stale transitions when the network is down. */
static struct k_spinlock lock;
static struct snapshot current;
static uint32_t boot_id[2];
static uint32_t sequence;

void telemetry_update(const struct occupancy *d, int64_t now_ms,
                      int pir, bool rise, int distance_mm, int error)
{
    struct snapshot sample = {
        .state = d->state, .health = d->health, .uptime_ms = now_ms,
        .quiet_ms = d->quiet_ms, .pir = pir, .rise = rise,
        .distance_mm = distance_mm, .error = error,
    };
    k_spinlock_key_t key = k_spin_lock(&lock);
    current = sample;
    k_spin_unlock(&lock, key);
}

static struct snapshot latest(void)
{
    k_spinlock_key_t key = k_spin_lock(&lock);
    struct snapshot sample = current;
    k_spin_unlock(&lock, key);
    if (k_uptime_get() - sample.uptime_ms > MAX_SAMPLE_GAP_MS) {
        sample.state = WAITING;
        sample.health = SENSOR_FAILED;
        sample.quiet_ms = 0;
        sample.pir = sample.distance_mm = -1;
        sample.rise = false;
        sample.error = -ETIMEDOUT;
    }
    return sample;
}

static int cmd_telemetry(const struct shell *sh, size_t argc, char **argv)
{
    static const char *const names[] = { "event", "periodic", "compare" };
    if (argc == 1) {
        shell_print(sh, "MQTT %s, mode %s", atomic_get(&online) ? "online" : "offline",
                    names[atomic_get(&requested)]);
        return 0;
    }
    for (int i = 0; i < ARRAY_SIZE(names); i++) {
        if (strcmp(argv[1], names[i]) != 0) {
            continue;
        }
        if (i == COMPARE && (!atomic_get(&online) || latest().state == WAITING)) {
            shell_error(sh, "Wait for MQTT and PIR warm-up before comparing.");
            return -EAGAIN;
        }
        atomic_set(&requested, i);
        shell_print(sh, "Requested %s mode", names[i]);
        return 0;
    }
    shell_error(sh, "Use telemetry [event|periodic|compare]");
    return -EINVAL;
}

SHELL_CMD_REGISTER(telemetry, NULL, "Show mode or select event, periodic or compare", cmd_telemetry);

static int send_sample(const char *topic, struct snapshot s, bool raw, struct totals *count)
{
    char payload[384];
    char extra[128] = "";
    if (raw) {
        int len = snprintf(extra, sizeof(extra),
            ",\"pir\":%d,\"pir_rise\":%d,\"distance_mm\":%d,\"ultrasonic_error\":%d",
            s.pir, s.rise, s.distance_mm, s.error);
        if (len < 0 || (size_t)len >= sizeof(extra)) {
            return -EMSGSIZE;
        }
    }
    int n = snprintf(payload, sizeof(payload),
        "{\"device_id\":\"pod-01\",\"boot_id\":\"%08x%08x\",\"sequence\":%u,"
        "\"occupancy\":\"%s\",\"sensor_health\":\"%s\","
        "\"uptime_ms\":%lld,\"quiet_ms\":%lld%s}",
        (unsigned)boot_id[0], (unsigned)boot_id[1], (unsigned)++sequence,
        state_names[s.state], health_names[s.health],
        (long long)s.uptime_ms, (long long)s.quiet_ms, extra);
    if (n < 0 || (size_t)n >= sizeof(payload)) {
        return -EMSGSIZE;
    }
    int rc = pod_publish(topic, payload);
    if (!rc) {
        count->messages++;
        count->bytes += n;
    }
    return rc;
}

static int run_session(void)
{
    struct schedule plan;
    struct totals raw = {0}, events = {0};
    bool first = true;
    int rc = 0;

    while (!rc && pod_network_ready()) {
        int64_t now = k_uptime_get();
        enum mode mode = atomic_get(&requested);
        if (!first && plan.mode == COMPARE && mode == COMPARE && now >= plan.end) {
            printk("60 s MQTT comparison (PUBACKs, JSON bytes)\n"
                   "Periodic: %u messages, %u bytes (%u scheduled)\n"
                   "Event: %u messages, %u bytes\n"
                   "Returning to event mode.\n",
                   raw.messages, raw.bytes, COMPARE_MS / SAMPLE_INTERVAL_MS,
                   events.messages, events.bytes);
            atomic_cas(&requested, COMPARE, EVENTS);
            mode = atomic_get(&requested);
        }
        if (first || plan.mode != mode) {
            first = false;
            schedule_start(&plan, mode, now);
            if (mode == COMPARE) {
                raw = events = (struct totals){0};
                printk("Comparing periodic and event telemetry for 60 s.\n");
            }
        }

        struct snapshot s = latest();
        unsigned actions = schedule_next(&plan, now, s.state, s.health);
        if (actions & SEND_STATE) {
            rc = send_sample(PREFIX "occupancy", s, false, &events);
        }
        if (!rc && (actions & SEND_FAULT)) {
            rc = send_sample(PREFIX "diagnostics", s, false, &events);
        }
        if (!rc && (actions & SEND_BEAT)) {
            rc = send_sample(PREFIX "heartbeat", s, false, &events);
        }
        if (!rc && (actions & SEND_RAW)) {
            rc = send_sample(PREFIX "raw", s, true, &raw);
        }
        k_msleep(mode == EVENTS ? 100 : 10);
    }
    return rc ? rc : -ENETDOWN;
}

static void publisher(void *a, void *b, void *c)
{
    sys_rand_get(boot_id, sizeof(boot_id));
    while (true) {
        if (!pod_network_ready()) {
            k_sleep(K_MSEC(500));
            continue;
        }
        int rc = pod_connect("pod-01-occupancy");
        if (!rc) {
            printk("MQTT connected. Publishing live occupancy.\n");
            atomic_set(&online, 1);
            rc = run_session();
            atomic_clear(&online);
            if (atomic_cas(&requested, COMPARE, EVENTS)) {
                printk("Comparison cancelled due to lost connection.\n");
            }
            pod_close(false);
        }
        printk("MQTT unavailable (%d). Retrying in 5 s.\n", rc);
        k_sleep(K_SECONDS(5));
    }
}

K_THREAD_DEFINE(pod_publisher, 5120, publisher, NULL, NULL, NULL, 5, 0, 0);
