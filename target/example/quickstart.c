#include <stdint.h>
#include <time.h>
#include <kevlens.h>

#define CTRL_LOOP 1

static volatile uint32_t sink;

static void control_step(void)          /* stands in for your work */
{
    for (uint32_t i = 0; i < 100000; i++) {
        sink += i;
    }
}

int main(void)
{
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    kevlens_name(CTRL_LOOP, "ctrl_loop");

    for (uint32_t i = 0; i < 2000; i++) {
        next.tv_nsec += 2000000;                            /* 2 ms period */
        if (next.tv_nsec >= 1000000000) {
            next.tv_nsec -= 1000000000;
            next.tv_sec++;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
        kevlens_release(CTRL_LOOP, i, &next);               /* when it should have started */
        kevlens_begin(CTRL_LOOP, i);
        control_step();
        kevlens_end(CTRL_LOOP, i);
    }
    return 0;
}
