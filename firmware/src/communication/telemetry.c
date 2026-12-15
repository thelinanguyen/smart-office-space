#include <errno.h>
#include <stdio.h>
#include <zephyr/kernel.h>
#include <zephyr/random/random.h>
#include "telemetry.h"
#include "transport.h"

#define PREFIX "pods/pod-01/"
#define HEARTBEAT_MS 10000

/* No backlog of stale transitions when the network is down. */
static struct k_spinlock lock;
static struct snapshot current;
static uint32_t boot_id[2];
static uint32_t sequence;

void telemetry_update(const struct occupancy *d, int64_t now_ms)
{
    struct snapshot sample = {d->state, d->health, now_ms, d->quiet_ms};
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
    }
    return sample;
}

static int send_sample(const char *topic, struct snapshot s)
{
    char payload[300];
    int n = snprintf(payload, sizeof(payload),
        "{\"device_id\":\"pod-01\",\"boot_id\":\"%08x%08x\",\"sequence\":%u,"
        "\"occupancy\":\"%s\",\"sensor_health\":\"%s\","
        "\"uptime_ms\":%lld,\"quiet_ms\":%lld}",
        (unsigned)boot_id[0], (unsigned)boot_id[1], (unsigned)++sequence,
        state_names[s.state], health_names[s.health],
        (long long)s.uptime_ms, (long long)s.quiet_ms);
    if (n < 0 || (size_t)n >= sizeof(payload)) {
        return -EMSGSIZE;
    }
    return pod_publish(topic, payload);
}

static int run_session(void)
{
    struct snapshot last = latest();
    int rc = send_sample(PREFIX "occupancy", last);
    int64_t next_beat = k_uptime_get() + HEARTBEAT_MS;

    while (!rc && pod_network_ready()) {
        struct snapshot s = latest();
        bool fault_changed = (s.health == SENSOR_FAILED) != (last.health == SENSOR_FAILED);
        if (s.state != last.state) {
            rc = send_sample(PREFIX "occupancy", s);
        }
        /* An isolated rejected echo is visible in the heartbeat. Reserve
         * diagnostics for sustained failures and recovery. */
        if (!rc && fault_changed) {
            rc = send_sample(PREFIX "diagnostics", latest());
        }
        last = s;
        if (!rc && k_uptime_get() >= next_beat) {
            rc = send_sample(PREFIX "heartbeat", latest());
            next_beat += HEARTBEAT_MS;
        }
        k_msleep(100);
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
            rc = run_session();
            pod_close(false);
        }
        printk("MQTT unavailable (%d). Retrying in 5 s.\n", rc);
        k_sleep(K_SECONDS(5));
    }
}

K_THREAD_DEFINE(pod_publisher, 5120, publisher, NULL, NULL, NULL, 5, 0, 0);
