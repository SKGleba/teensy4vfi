# SPDX-License-Identifier: MIT

cmake_minimum_required(VERSION 3.13)

include(pico-sdk/pico_sdk_init.cmake)

project(pico_rpz4t4)

pico_sdk_init()
  
add_executable(rpz4t4 main.c usb-descriptors.c)

pico_generate_pio_header(rpz4t4 ${CMAKE_CURRENT_LIST_DIR}/uart_rx.pio)
pico_generate_pio_header(rpz4t4 ${CMAKE_CURRENT_LIST_DIR}/uart_tx.pio)

target_include_directories(rpz4t4 PUBLIC
	./
	../pico-sdk/lib/tinyusb/src)

target_link_libraries(rpz4t4
	pico_multicore
	pico_stdlib
	hardware_flash
	tinyusb_device
    hardware_pio)

pico_add_extra_outputs(rpz4t4)
