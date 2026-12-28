/*
 * Run the ESP32 sensing loop and drive the status LEDs.
 * After PIR warm-up, combine the current motion level, captured rising
 * edges and ultrasonic distance in each call to occupancy_update().
 * Connected builds also pass the latest reading to the MQTT publisher.
 */

#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/sys/printk.h>

#include <zephyr/input/input.h>
#ifdef CONFIG_SHELL
#include <zephyr/shell/shell.h>
#endif

#include "indicator.h"
#ifdef CONFIG_MQTT_LIB
#include "communication/telemetry.h"
#include "communication/transport.h"
#else
#define telemetry_update(...) ((void)0)
#endif

static const struct gpio_dt_spec pir =
    GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), pir_gpios);

static const struct device *ultrasonic =
    DEVICE_DT_GET(DT_NODELABEL(ultrasonic));

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static bool led_ready;

static struct indicator_test led_test = { .mode = AUTOMATIC };
static struct k_spinlock led_test_lock;

static const struct gpio_dt_spec indicators[] = {
    [GREEN] = GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), green_gpios),
    [YELLOW] = GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), yellow_gpios),
    [RED] = GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), red_gpios),
};
static bool indicators_ready;

static void show_indicator(enum indicator color)
{
    static enum indicator previous = DARK;
    if (!indicators_ready || previous == color) {
        return;
    }
    if (previous != DARK) {
        gpio_pin_set_dt(&indicators[previous], 0);
    }
    if (color != DARK) {
        gpio_pin_set_dt(&indicators[color], 1);
    }
    previous = color;
}

static bool configure_indicators(void)
{
    for (size_t i = 0; i < ARRAY_SIZE(indicators); i++) {
        if (!gpio_is_ready_dt(&indicators[i]) ||
            gpio_pin_configure_dt(&indicators[i], GPIO_OUTPUT_INACTIVE) < 0) {
            printk("External LED setup failed at index %u\n", (unsigned int)i);
            return false;
        }
    }
    return true;
}

static struct occupancy detector;

#ifdef POD_QUICK_DEMO

static void apply_timers(void)
{
    struct demo_timers next;
    if (!pod_take_timers(&next)) {
        return;
    }
    struct demo_timers old = demo_defaults(detector.timers);
    if (same_timers(old, next)) {
        return;
    }
    /* A new window length must start with an empty ring and fresh evidence. */
    if (old.vacancy_s != next.vacancy_s) {
        memset(&detector, 0, sizeof(detector));
    }
    detector.timers = next;
    k_spinlock_key_t key = k_spin_lock(&led_test_lock);
    led_test.timers = next;
    if (led_test.mode == GREEN) {
        indicator_select(&led_test, AUTOMATIC, 0);
    }
    k_spin_unlock(&led_test_lock, key);
    printk("Developer timers: vacancy %u s, green %u s, return on vacancy %u\n",
           next.vacancy_s, next.green_s, next.return_on_vacancy);
}
#else
#define apply_timers() ((void)0)
#endif

static struct gpio_callback pir_callback;
static K_SEM_DEFINE(pir_rise, 0, 1);

#ifndef POD_LED_CHECK
/* The input callback and shell only change the mode. The sensing thread
 * remains the sole writer of the LED pins and owns the real detector. */
static void on_boot_button(struct input_event *event, void *user_data)
{
    if (event->type != INPUT_EV_KEY || event->code != DT_PROP(DT_ALIAS(sw0), zephyr_code)) {
        return;
    }
    k_spinlock_key_t key = k_spin_lock(&led_test_lock);
    indicator_button(&led_test, event->value != 0, k_uptime_get());
    k_spin_unlock(&led_test_lock, key);
}

INPUT_CALLBACK_DEFINE(DEVICE_DT_GET(DT_PARENT(DT_ALIAS(sw0))), on_boot_button, NULL);

#ifdef CONFIG_SHELL
static int cmd_podled(const struct shell *sh, size_t argc, char **argv)
{
    static const char *const names[] = {
        [GREEN] = "green", [YELLOW] = "yellow", [RED] = "red", [AUTOMATIC] = "auto",
    };
    enum indicator request = AUTOMATIC;
    if (argc == 2) {
        size_t i;
        for (i = 0; i < ARRAY_SIZE(names); i++) {
            if (names[i] && !strcmp(argv[1], names[i])) {
                break;
            }
        }
        if (i == ARRAY_SIZE(names)) {
            shell_error(sh, "Use podled [green|yellow|red|auto]");
            return -EINVAL;
        }
        request = (enum indicator)i;
    }

    k_spinlock_key_t key = k_spin_lock(&led_test_lock);
    int64_t now = k_uptime_get();
    if (argc == 2) {
        indicator_select(&led_test, request, now);
    }
    indicator_tick(&led_test, now);
    enum indicator mode = led_test.mode;
    int seconds = mode == AUTOMATIC ? 0 : (int)((led_test.until_ms - now + 999) / 1000);
    k_spin_unlock(&led_test_lock, key);

    if (mode == AUTOMATIC) {
        shell_print(sh, "External LEDs follow the detector.");
#ifdef POD_QUICK_DEMO
    } else if (mode == GREEN) {
        shell_print(sh, "Manual green. Check Developer for the return policy "
                    "(%d s left).", seconds);
#endif
    } else {
        shell_print(sh, "LED test: %s (%d s left). Sensor failure cancels the test.",
                    names[mode], seconds);
    }
    return 0;
}
SHELL_CMD_ARG_REGISTER(podled, NULL, "Test external LEDs: podled [green|yellow|red|auto]",
                       cmd_podled, 1, 1);
#endif
#endif

/* Render from uptime so blinking never delays acquisition. */
static void update_led(int64_t now_ms)
{
    k_spinlock_key_t key = k_spin_lock(&led_test_lock);
    enum indicator color = indicator_output(&led_test, detector.state, detector.health, now_ms);
    k_spin_unlock(&led_test_lock, key);
    show_indicator(color);

    if (!led_ready) {
        return;
    }
    bool on;
    if (detector.health == SENSOR_FAILED) {
        int phase = now_ms % 2000;
        on = phase < 250 || (phase >= 500 && phase < 750);
    } else if (detector.state == CHECKING) {
        on = now_ms % 600 < 300;
    } else if (detector.state == WAITING || detector.state == POSSIBLY_VACANT) {
        on = now_ms % 2000 < 1000;
    } else {
        on = detector.state == OCCUPIED;
    }
    gpio_pin_set_dt(&led, on);
}

#ifdef POD_LED_CHECK
/* Advance the detector's clock in sample increments, pausing only at
 * the three observations. No live data or MQTT in this build. */
static void check_vacancy_led(void)
{
    printk("Offline LED check - simulated PIR and distance\n");
    show_indicator(DARK);
    k_sleep(K_SECONDS(1));
    const int departure_ms = 5000;
    const int end_ms = departure_ms + VACANCY_TIME_MS;
    for (int t = 0; t <= end_ms; t += SAMPLE_INTERVAL_MS) {
        /* Simulate a 100 mm movement, then a steady echo with PIR low. */
        occupancy_update(&detector, t, t < departure_ms, t < 2000 ? 500 : 400);
        update_led(t);
        if (t == departure_ms || t == end_ms - SAMPLE_INTERVAL_MS || t == end_ms) {
            printk("Simulated %s health=%s quiet_ms=%lld\n",
                   state_names[detector.state], health_names[detector.health],
                   (long long)detector.quiet_ms);
            if (t < end_ms) {
                k_sleep(K_SECONDS(2));
            }
        }
    }
}
#endif

static int init_failed(const char *reason)
{
    detector.health = SENSOR_FAILED;
    telemetry_update(&detector, k_uptime_get(), -1, false, -1, -ENODATA);
    printk("Sensor health FAILED - %s\n", reason);
    while (led_ready || indicators_ready) {
        update_led(k_uptime_get());
        k_msleep(100);
    }
    return -EIO;
}

static void on_pir_rise(const struct device *port, struct gpio_callback *cb,
                        uint32_t pins)
{
    k_sem_give(&pir_rise);
}

int main(void)
{
    struct sensor_value distance;

    led_ready = gpio_is_ready_dt(&led) &&
                gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE) == 0;
    if (!led_ready) {
        printk("Status LED unavailable\n");
    }

    indicators_ready = configure_indicators();

    if (!gpio_is_ready_dt(&pir) ||
        !device_is_ready(ultrasonic)) {
        return init_failed("Device not ready");
    }

    if (gpio_pin_configure_dt(&pir, GPIO_INPUT) < 0) {
        return init_failed("PIR configuration failed");
    }

#ifdef CONFIG_MQTT_LIB
#ifdef POD_QUICK_DEMO
    printk("Demo timers enabled. Run gateway/start.py --developer.\n");
#endif
#ifdef POD_AUTO_WIFI
    printk("Automatic Wi-Fi enabled. Use wifi status to check association.\n");
#else
    printk("Use wifi connect to enable MQTT. Sensing runs independently.\n");
#endif
#endif
    printk("PIR warming up...\n");
    int64_t ready_ms = k_uptime_get() + 60000;
    if (indicators_ready) {
        printk("LED test: green, yellow, red (1 second each)\n");
        const enum indicator sequence[] = { GREEN, YELLOW, RED };
        for (size_t i = 0; i < ARRAY_SIZE(sequence); i++) {
            show_indicator(sequence[i]);
            k_sleep(K_SECONDS(1));
        }
    }
#ifdef POD_LED_CHECK
    check_vacancy_led();
    return 0; /* Leave the final LED on until reset. */
#endif
    while (k_uptime_get() < ready_ms) {
        apply_timers();
        telemetry_update(&detector, k_uptime_get(), -1, false, -1, -ENODATA);
        update_led(k_uptime_get());
        k_msleep(100);
    }

    gpio_init_callback(&pir_callback, on_pir_rise, BIT(pir.pin));
    if (gpio_add_callback(pir.port, &pir_callback) < 0 ||
        gpio_pin_interrupt_configure_dt(&pir, GPIO_INT_EDGE_TO_ACTIVE) < 0) {
        return init_failed("PIR interrupt configuration failed");
    }

#ifndef CONFIG_MQTT_LIB
    printk("uptime_ms,pir,distance_mm,ultrasonic_error,pir_rise,"
           "short_range_mm,medium_range_mm,quiet_ms,state,sensor_health\n");
#endif

    while (1) {
        apply_timers();
        int mm = -1;

        int ret = sensor_sample_fetch(ultrasonic);

        if (ret == 0) {
            ret = sensor_channel_get(
                ultrasonic,
                SENSOR_CHAN_DISTANCE,
                &distance);
        }

        if (ret == 0) {
            mm = distance.val1 * 1000
               + distance.val2 / 1000;
            if (mm < MIN_ECHO_MM || mm > MAX_ECHO_MM) {
                ret = -ERANGE; /* Keep the raw value visible in the log. */
            }
        }

        int motion = gpio_pin_get_dt(&pir);
        /* Preserve short PIR pulses that ended between samples. */
        bool rise = k_sem_take(&pir_rise, K_NO_WAIT) == 0;
        int64_t now_ms = k_uptime_get();
        occupancy_update(&detector, now_ms, rise && motion >= 0 ? 1 : motion, mm);

        update_led(now_ms);
        telemetry_update(&detector, now_ms, motion, rise, mm, ret);
#ifndef CONFIG_MQTT_LIB
        printk("%lld,%d,%d,%d,%d,%d,%d,%lld,%s,%s\n",
               (long long)now_ms, motion, mm, ret, rise,
               detector.short_range_mm, detector.medium_range_mm,
               (long long)detector.quiet_ms,
               state_names[detector.state], health_names[detector.health]);
#endif

        k_msleep(SAMPLE_INTERVAL_MS);
    }

    return 0;
}
