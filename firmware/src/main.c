#include <zephyr/kernel.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/sys/printk.h>

static const struct gpio_dt_spec pir =
    GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), pir_gpios);

int main(void)
{
    if (!gpio_is_ready_dt(&pir)) {
        printk("GPIO device not ready\n");
        return 0;
    }

    int result = gpio_pin_configure_dt(&pir, GPIO_INPUT);
    if (result < 0) {
        printk("GPIO configuration failed\n");
        return 0;
    }

    printk("PIR sensor warming up...\n");
    k_sleep(K_SECONDS(60));

    printk("PIR sensor test started\n");

    while (1) {
        int state = gpio_pin_get_dt(&pir);

        if (state < 0) {
            printk("Sensor read error\n");
        } else if (state == 1) {
            printk("Motion detected\n");
        } else {
            printk("No motion\n");
        }

        k_msleep(200);
    }

    return 0;
}