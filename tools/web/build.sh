#!/bin/sh
# Rebuild the bundled decoder with clang and wasm-ld. minimp3.h is CC0.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/stdlib.h" "$tmp/string.h" "$tmp/decoder.o"; rmdir "$tmp"' EXIT
# The freestanding build uses only clang's memory builtins from libc.
touch "$tmp/stdlib.h" "$tmp/string.h"
clang --target=wasm32 -ffreestanding -mbulk-memory -O3 -I"$tmp" -c decoder.c -o "$tmp/decoder.o"
wasm-ld --no-entry --strip-all --export-memory --export=input_ptr --export=output_ptr \
    --export=consumed --export=sample_rate --export=channels --export=decode \
    "$tmp/decoder.o" -o ../../web/decoder.wasm
