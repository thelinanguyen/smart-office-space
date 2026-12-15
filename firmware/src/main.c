#include <errno.h>
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/sys/printk.h>

#include "occupancy.h"

static const struct gpio_dt_spec pir =
    GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), pir_gpios);

static const struct device *ultrasonic =
    DEVICE_DT_GET(DT_NODELABEL(ultrasonic));

static struct occupancy detector;
static struct gpio_callback pir_callback;
static K_SEM_DEFINE(pir_rise, 0, 1);

static const char *const state_names[] = {
    [WAITING] = "WAITING",
    [CHECKING] = "CHECKING",
    [OCCUPIED] = "OCCUPIED",
    [POSSIBLY_VACANT] = "POSSIBLY_VACANT",
    [VACANT] = "VACANT",
};

static void on_pir_rise(const struct device *port, struct gpio_callback *cb,
                        uint32_t pins)
{
    k_sem_give(&pir_rise);
}

int main(void)
{
    struct sensor_value distance;

    if (!gpio_is_ready_dt(&pir) ||
        !device_is_ready(ultrasonic)) {
        printk("Device not ready\n");
        return 0;
    }

    if (gpio_pin_configure_dt(&pir, GPIO_INPUT) < 0) {
        printk("PIR configuration failed\n");
        return 0;
    }

    printk("PIR warming up...\n");
    k_sleep(K_SECONDS(60));

    gpio_init_callback(&pir_callback, on_pir_rise, BIT(pir.pin));
    if (gpio_add_callback(pir.port, &pir_callback) < 0 ||
        gpio_pin_interrupt_configure_dt(&pir, GPIO_INT_EDGE_TO_ACTIVE) < 0) {
        printk("PIR interrupt configuration failed\n");
        return 0;
    }

    /* A person may already be present when warm-up finishes. */
    int initial = gpio_pin_get_dt(&pir);
    if (initial < 0) {
        printk("PIR read failed: %d\n", initial);
        return 0;
    }
    if (initial == 1) {
        k_sem_give(&pir_rise);
    }

    printk("Waiting for PIR motion\n");
    printk("uptime_ms,pir,distance_mm,ultrasonic_error,pir_rise,"
           "short_range_mm,medium_range_mm,quiet_ms,state\n");

    while (1) {
        bool idle = detector.state == WAITING || detector.state == VACANT;
        if (idle) {
            k_sem_take(&pir_rise, K_FOREVER);
        }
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
        bool rise = idle || k_sem_take(&pir_rise, K_NO_WAIT) == 0;
        int64_t now_ms = k_uptime_get();
        occupancy_update(&detector, now_ms, rise ? 1 : motion, mm);

        printk("%lld,%d,%d,%d,%d,%d,%d,%lld,%s\n",
               (long long)now_ms, motion, mm, ret, rise,
               detector.short_range_mm, detector.medium_range_mm,
               (long long)detector.quiet_ms,
               state_names[detector.state]);

        k_msleep(SAMPLE_INTERVAL_MS);
    }

    return 0;
}
