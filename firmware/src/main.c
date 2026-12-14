#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/sys/printk.h>

static const struct device *ultrasonic =
    DEVICE_DT_GET(DT_NODELABEL(ultrasonic));

int main(void)
{
    struct sensor_value distance;

    if (!device_is_ready(ultrasonic)) {
        printk("Ultrasonic sensor not ready\n");
        return 0;
    }

    printk("Ultrasonic sensor test started\n");

    while (1) {
        int ret = sensor_sample_fetch(ultrasonic);

        if (ret == 0) {
            ret = sensor_channel_get(
                ultrasonic,
                SENSOR_CHAN_DISTANCE,
                &distance);
        }

        if (ret == 0) {
            int mm = distance.val1 * 1000
                   + distance.val2 / 1000;

            printk("Distance: %d mm\n", mm);
        } else {
            printk("Measurement failed: %d\n", ret);
        }

        k_msleep(200);
    }

    return 0;
}