cmake_minimum_required(VERSION 3.20.0)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})

project(smart_pod)

target_sources(app PRIVATE src/main.c src/occupancy.c)

if(CONFIG_MQTT_LIB)
    include(mqtt.cmake)
    target_sources(app PRIVATE src/communication/telemetry.c)
endif()
