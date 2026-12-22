/*
 * Run the ESP32 sensing loop and drive the status LEDs.
 * After PIR warm-up, combine the current motion level, captured rising
 * edges and ultrasonic distance in each call to occupancy_update().
 * Connected builds also pass the latest reading to the MQTT publisher.
 */

#include <errno.h>
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/sys/printk.h>

#include "occupancy.h"
#ifdef CONFIG_MQTT_LIB
#include "communication/telemetry.h"
#else
#define telemetry_update(...) ((void)0)
#endif

static const struct gpio_dt_spec pir =
    GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), pir_gpios);

static const struct device *ultrasonic =
    DEVICE_DT_GET(DT_NODELABEL(ultrasonic));

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static bool led_ready;

enum indicator { GREEN, YELLOW, RED, DARK };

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
static struct gpio_callback pir_callback;
static K_SEM_DEFINE(pir_rise, 0, 1);

/* Render from uptime so blinking never delays acquisition. */
static void update_led(int64_t now_ms)
{
    /* Green is reserved for a healthy, confirmed vacancy. */
    if (detector.health == SENSOR_FAILED) {
        show_indicator(now_ms % 600 < 300 ? YELLOW : DARK);
    } else if (detector.state == OCCUPIED) {
        show_indicator(RED);
    } else if (detector.state == VACANT && detector.health == SENSOR_OK) {
        show_indicator(GREEN);
    } else {
        show_indicator(YELLOW);
    }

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
