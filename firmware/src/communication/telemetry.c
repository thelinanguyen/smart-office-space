/*
 * Publish the latest sensor snapshot from a dedicated Zephyr thread.
 * Copy the snapshot under a short lock, then release it before formatting
 * JSON or waiting for MQTT acknowledgements. The telemetry shell command
 * selects the reporting mode and starts the one-minute comparison.
 */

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

#ifdef POD_AUTO_WIFI
#include <zephyr/net/net_if.h>
#include <zephyr/net/wifi_mgmt.h>
#include "pod_wifi.h"
#endif

#ifdef POD_QUICK_DEMO
/* Shortened vacancy timing must never supply the ordinary booking service. */
#define PREFIX "pods/pod-01/demo/"
#else
#define PREFIX "pods/pod-01/"
#endif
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
#ifdef POD_QUICK_DEMO
        .timers = demo_defaults(d->timers),
#endif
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
#ifdef POD_QUICK_DEMO
    char timing[40];
    snprintf(timing, sizeof(timing), ",\"timers\":[%u,%u,%u]",
             s.timers.vacancy_s, s.timers.green_s, s.timers.return_on_vacancy);
#else
    const char *timing = "";
#endif
    int n = snprintf(payload, sizeof(payload),
        "{\"device_id\":\"pod-01\",\"boot_id\":\"%08x%08x\",\"sequence\":%u,"
        "\"occupancy\":\"%s\",\"sensor_health\":\"%s\","
        "\"uptime_ms\":%lld,\"quiet_ms\":%lld%s%s}",
        (unsigned)boot_id[0], (unsigned)boot_id[1], (unsigned)++sequence,
        state_names[s.state], health_names[s.health],
        (long long)s.uptime_ms, (long long)s.quiet_ms, extra, timing);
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
#ifdef POD_QUICK_DEMO
    struct demo_timers last = {0};
#endif
    int rc = 0;

    while (!rc && pod_network_ready()) {
#ifdef POD_QUICK_DEMO
        rc = pod_service_input();
        if (rc) {
            break;
        }
#endif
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
#ifdef POD_QUICK_DEMO
        if (!same_timers(last, s.timers)) {
            actions |= SEND_STATE;
            last = s.timers;
        }
#endif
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

#ifdef POD_AUTO_WIFI
/* Called only by the publisher. Leave association and DHCP alone while busy. */
static void join_if_disconnected(void)
{
    static int64_t next_try;
    int64_t now = k_uptime_get();
    if (now < next_try) {
        return;
    }
    struct net_if *iface = net_if_get_default();
    struct wifi_iface_status status = {0};
    if (!iface || net_mgmt(NET_REQUEST_WIFI_IFACE_STATUS, iface, &status, sizeof(status))
        || (status.state != WIFI_STATE_DISCONNECTED && status.state != WIFI_STATE_INACTIVE)) {
        return;
    }
    struct wifi_connect_req_params request = {
        .ssid = pod_ssid, .ssid_length = sizeof(pod_ssid) - 1,
        .psk = pod_psk, .psk_length = sizeof(pod_psk) - 1,
        .security = WIFI_SECURITY_TYPE_PSK,
        .channel = WIFI_CHANNEL_ANY, .band = WIFI_FREQ_BAND_UNKNOWN,
        .mfp = WIFI_MFP_OPTIONAL, .timeout = 15,
    };
    next_try = now + 15000;
    int rc = net_mgmt(NET_REQUEST_WIFI_CONNECT, iface, &request, sizeof(request));
    printk("Wi-Fi join request returned %d (0 means submitted).\n", rc);
}
#endif

static void publisher(void *a, void *b, void *c)
{
    sys_rand_get(boot_id, sizeof(boot_id));
    while (true) {
        if (!pod_network_ready()) {
#ifdef POD_AUTO_WIFI
            join_if_disconnected();
#endif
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
