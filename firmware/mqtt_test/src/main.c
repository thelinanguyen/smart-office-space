#include <zephyr/kernel.h>
#include "transport.h"

#define TOPIC "pods/pod-01/diagnostics"

int main(void)
{
    printk("MQTT test: use wifi connect to join the network.\n");
    while (true) {
        if (!pod_network_ready()) {
            k_sleep(K_MSEC(500));
            continue;
        }
        int rc = pod_connect("pod-01-esp32-test");
        if (!rc) {
            printk("MQTT connected. Publishing to " TOPIC "\n");
            rc = pod_publish(TOPIC, "{\"device_id\":\"pod-01\",\"event\":\"mqtt_test\"}");
            pod_close(rc == 0);
        }
        if (!rc) {
            printk("MQTT PUBACK received. Test complete.\n");
            return 0;
        }
        printk("MQTT test failed (%d). Retrying in 5 s.\n", rc);
        k_sleep(K_SECONDS(5));
    }
}
