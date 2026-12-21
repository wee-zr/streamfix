// Fixed memory, one decoder per connection. No WASI or imported functions.
#define MINIMP3_IMPLEMENTATION
#define MINIMP3_ONLY_MP3
#define MINIMP3_FLOAT_OUTPUT
#define MINIMP3_NO_SIMD
static int memcmp(const unsigned char *a, const char *b, unsigned n) {
    for (unsigned i = 0; i < n; i++) if (a[i] != b[i]) return a[i] - b[i];
    return 0;
}
#define memcpy __builtin_memcpy
#define memmove __builtin_memmove
#define memset __builtin_memset
#include "minimp3.h"

static mp3dec_t decoder;
static mp3dec_frame_info_t info;
static uint8_t input[16384];
static float pcm[MINIMP3_MAX_SAMPLES_PER_FRAME];

uint8_t *input_ptr(void) { return input; }
float *output_ptr(void) { return pcm; }
int consumed(void) { return info.frame_bytes; }
int sample_rate(void) { return info.hz; }
int channels(void) { return info.channels; }
int decode(int size) {
    if (size < 0 || size > sizeof(input)) return -1;
    return mp3dec_decode_frame(&decoder, input, size, pcm, &info);
}
