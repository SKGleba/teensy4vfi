#!/bin/sh

[[ -z "$PICO_BUILD_DIR" ]] && PICO_BUILD_DIR=build
[[ -z "$PICO_SDK_DIR" ]] && PICO_SDK_DIR=pico-sdk

if [ ! -d "$PICO_SDK_DIR" ]; then
	echo "PICO_SDK_DIR=$PICO_SDK_DIR not found"
	exit 1
fi

mkdir -p $PICO_BUILD_DIR
cmake -B $PICO_BUILD_DIR
make -C $PICO_BUILD_DIR
