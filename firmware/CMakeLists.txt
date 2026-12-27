cmake_minimum_required(VERSION 3.20.0)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})

project(smart_pod)

target_sources(app PRIVATE src/main.c src/occupancy.c)

option(POD_LED_CHECK "Replay simulated occupancy on the external LEDs offline" OFF)
option(POD_QUICK_DEMO "Use short vacancy timing and separate MQTT topics for filming" OFF)
if(POD_QUICK_DEMO)
    if(NOT CONFIG_MQTT_LIB OR POD_LED_CHECK)
        message(FATAL_ERROR "POD_QUICK_DEMO requires a connected build without POD_LED_CHECK")
    endif()
    target_compile_definitions(app PRIVATE POD_QUICK_DEMO=1)
    message(STATUS "Quick demo enabled: 20 s vacancy, demo MQTT topics only")
endif()

if(POD_LED_CHECK)
    if(CONFIG_MQTT_LIB)
        message(FATAL_ERROR "Use a separate offline build for POD_LED_CHECK")
    endif()
    target_compile_definitions(app PRIVATE POD_LED_CHECK=1)
endif()

if(CONFIG_MQTT_LIB)
    include(mqtt.cmake)
    target_sources(app PRIVATE src/communication/telemetry.c)

    # Use hex byte arrays so quotes and backslashes in a password stay data.
    set(profile "${config_dir}/wifi.json")
    file(GLOB wifi_profile CONFIGURE_DEPENDS "${profile}")
    if(wifi_profile)
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${profile}")
        file(READ "${profile}" credentials)
        foreach(field ssid psk)
            string(JSON value ERROR_VARIABLE error GET "${credentials}" ${field})
            string(LENGTH "${value}" length)
            if(error OR NOT value MATCHES "^([0-9a-f][0-9a-f])+$" OR
               (field STREQUAL "ssid" AND length GREATER 64) OR
               (field STREQUAL "psk" AND (length LESS 16 OR length GREATER 126)))
                message(FATAL_ERROR "Invalid Wi-Fi profile. Run firmware/setup_wifi.py again.")
            endif()
            string(REGEX REPLACE "(..)" "0x\\1," ${field}_bytes "${value}")
        endforeach()
        configure_file(wifi.h.in private/pod_wifi.h @ONLY FILE_PERMISSIONS OWNER_READ OWNER_WRITE)
        target_compile_definitions(app PRIVATE POD_AUTO_WIFI=1)
        message(STATUS "Pod Wi-Fi auto-connect enabled")
    else()
        message(STATUS "No pod Wi-Fi profile. Use the serial shell to connect.")
    endif()
endif()
