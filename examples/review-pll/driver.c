#include <stdint.h>

void set_clock_divider(volatile uint32_t *divider, uint32_t value) {
    *divider = value;
}
