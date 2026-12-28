/*
 * Manage the connection to the local broker with Zephyr's MQTT client.
 * Process network events while waiting for the broker to accept a connection
 * or acknowledge a QoS 1 publication. Return errors to the publisher so it
 * can retry the session.
 */

#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/net/mqtt.h>
#include <zephyr/net/net_if.h>
#include <zephyr/net/socket.h>
#include "broker.h"
#include "transport.h"

static uint8_t rx[512], tx[512];
static struct mqtt_client client;
static struct net_sockaddr_in broker;
static struct mqtt_utf8 user = MQTT_UTF8_LITERAL("pod-01");
static struct mqtt_utf8 password = MQTT_UTF8_LITERAL(POD_KEY);
static uint16_t packet_id;

/* Only the calling thread services the MQTT socket and its callbacks. */
static bool connected, acknowledged;
static int failure;

#ifdef POD_QUICK_DEMO
/* The MQTT thread hands updates to the sensor loop between readings. */
K_MSGQ_DEFINE(timer_updates, sizeof(struct demo_timers), 1, 1);

bool pod_take_timers(struct demo_timers *timers)
{
    return k_msgq_get(&timer_updates, timers, K_NO_WAIT) == 0;
}

static void receive_timers(struct mqtt_client *c, const struct mqtt_publish_param *msg)
{
    const struct mqtt_utf8 *topic = &msg->message.topic.topic;
    uint8_t bytes[TIMER_BYTES];
    struct demo_timers timers;
    if (msg->message.payload.len != sizeof(bytes)) {
        /* Close on unexpected length rather than leave a partially read frame. */
        failure = -EMSGSIZE;
        return;
    }
    failure = mqtt_readall_publish_payload(c, bytes, sizeof(bytes));
    if (failure || msg->retain_flag || topic->size != sizeof(TIMER_TOPIC) - 1 ||
        memcmp(topic->utf8, TIMER_TOPIC, topic->size) ||
        !parse_timers(bytes, sizeof(bytes), &timers)) {
        return;
    }
    k_msgq_purge(&timer_updates);
    k_msgq_put(&timer_updates, &timers, K_NO_WAIT);
}

int pod_service_input(void)
{
    int rc = mqtt_input(&client);
    return rc && rc != -EAGAIN ? rc : failure;
}
#endif

static void on_event(struct mqtt_client *c, const struct mqtt_evt *evt)
{
    if (evt->result) {
        failure = evt->result;
    } else if (evt->type == MQTT_EVT_CONNACK) {
        connected = true;
    } else if (evt->type == MQTT_EVT_PUBACK && evt->param.puback.message_id == packet_id) {
        acknowledged = true;
#ifdef POD_QUICK_DEMO
    } else if (evt->type == MQTT_EVT_PUBLISH) {
        receive_timers(c, &evt->param.publish);
    } else if (evt->type == MQTT_EVT_SUBACK) {
        const struct mqtt_binstr *codes = &evt->param.suback.return_codes;
        if (codes->len != 1 || codes->data[0] != MQTT_QOS_0_AT_MOST_ONCE) {
            printk("Timer subscription denied. Restart the demo broker with updated ACLs.\n");
        }
#endif
    } else if (evt->type == MQTT_EVT_DISCONNECT) {
        failure = -ENOTCONN;
    }
}

static int wait_for(const bool *done)
{
    struct zsock_pollfd fd = { .fd = client.transport.tcp.sock, .events = ZSOCK_POLLIN };
    int64_t deadline = k_uptime_get() + 5000;

    while (!*done && !failure) {
        int remaining = deadline - k_uptime_get();
        if (remaining <= 0) {
            return -ETIMEDOUT;
        }
        int rc = zsock_poll(&fd, 1, remaining);
        if (rc < 0) {
            return -errno;
        }
        if (rc == 0) {
            return -ETIMEDOUT;
        }
        if (!(fd.revents & ZSOCK_POLLIN)) {
            return -ECONNRESET;
        }
        rc = mqtt_input(&client);
        if (rc && rc != -EAGAIN) {
            return rc;
        }
    }
    return failure;
}

bool pod_network_ready(void)
{
    struct net_if *iface = net_if_get_default();
    return iface && net_if_is_up(iface) &&
           net_if_ipv4_get_global_addr(iface, NET_ADDR_PREFERRED);
}

int pod_connect(const char *id)
{
    broker.sin_family = NET_AF_INET;
    broker.sin_port = net_htons(1884);
    if (net_addr_pton(NET_AF_INET, BROKER_IP, &broker.sin_addr)) {
        return -EINVAL;
    }
    printk("Connecting to " BROKER_IP ":1884\n");
    connected = acknowledged = false;
    failure = 0;
    mqtt_client_init(&client);
    client.broker = &broker;
    client.evt_cb = on_event;
    client.client_id.utf8 = (uint8_t *)id;
    client.client_id.size = strlen(id);
    client.user_name = &user;
    client.password = &password;
    client.protocol_version = MQTT_VERSION_3_1_1;
    client.transport.type = MQTT_TRANSPORT_NON_SECURE;
    client.rx_buf = rx;
    client.rx_buf_size = sizeof(rx);
    client.tx_buf = tx;
    client.tx_buf_size = sizeof(tx);

    int rc = mqtt_connect(&client);
    if (rc) {
        return rc;
    }
    rc = wait_for(&connected);
#ifdef POD_QUICK_DEMO
    if (!rc) {
        /* Non-retained, idempotent commands. The gateway retries until the
         * sensor loop reports the actual values in a telemetry snapshot. */
        static const struct mqtt_topic topic = {
            .topic = MQTT_UTF8_LITERAL(TIMER_TOPIC),
            .qos = MQTT_QOS_0_AT_MOST_ONCE,
        };
        const struct mqtt_subscription_list sub = {
            .list = &topic, .list_count = 1, .message_id = 1,
        };
        packet_id = sub.message_id;
        rc = mqtt_subscribe(&client, &sub);
    }
#endif
    if (rc) {
        mqtt_abort(&client);
    }
    return rc;
}

int pod_publish(const char *topic, const char *payload)
{
    struct mqtt_publish_param msg = {0};
    acknowledged = false;
    if (++packet_id == 0) {
        packet_id = 1;
    }
    msg.message.topic.topic.utf8 = (uint8_t *)topic;
    msg.message.topic.topic.size = strlen(topic);
    msg.message.topic.qos = MQTT_QOS_1_AT_LEAST_ONCE;
    msg.message.payload.data = (uint8_t *)payload;
    msg.message.payload.len = strlen(payload);
    msg.message_id = packet_id;
    int rc = mqtt_publish(&client, &msg);
    return rc ? rc : wait_for(&acknowledged);
}

void pod_close(bool clean)
{
    if (!clean || mqtt_disconnect(&client, NULL)) {
        mqtt_abort(&client);
    }
}
