/* شبیه‌سازی منطق روی کامپیوتر: ۴۵ دقیقه کار + فشردن دکمه */
#include <stdio.h>
#include <stdlib.h>
#include "../control.h"

static ctrl_t c;
static unsigned long t;   /* تیک */
static int fails;

static void run(unsigned long ticks, int btn)
{
    while (ticks--) {
        uint8_t before = c.motors;
        ctrl_tick(&c, (uint8_t)btn);
        t++;
        int on = __builtin_popcount(c.motors);
        if (c.state != ST_STARTUP && on < 2) {
            printf("FAIL t=%.2fs only %d motor(s) on\n", t / 125.0, on);
            fails++;
        }
        if (c.motors != before)
            printf("%8.2fs  motors=%c%c%c  led=%d\n", t / 125.0,
                   c.motors & 1 ? '1' : '-', c.motors & 2 ? '2' : '-',
                   c.motors & 4 ? '3' : '-', c.led);
    }
}

static void press(void) { run(SEC(0.2), 1); run(SEC(0.2), 0); }

static void expect(const char *what, uint8_t motors, uint8_t led)
{
    if (c.motors != motors || c.led != led) {
        printf("FAIL %s: motors=%u led=%u\n", what, c.motors, c.led);
        fails++;
    } else printf("  ok: %s\n", what);
}

int main(void)
{
    ctrl_init(&c);
    run(SEC(3), 0);                 expect("startup -> all on", 7, 0);
    run(SEC(0.01), 1); run(SEC(0.02), 0);
                                    expect("bounce < 48ms ignored", 7, 0);
    press();                        expect("auto: motor1 resting", 6, 1);
    run(SEC(303), 0);               expect("after 5min motor2 resting", 5, 1);
    run(SEC(302), 0);               expect("after 10min motor3 resting", 3, 1);
    run(SEC(302), 0);               expect("after 15min motor1 resting", 6, 1);
    run(SEC(30 * 60), 0);
    press();                        expect("button -> manual all on", 7, 0);
    run(SEC(600), 0);               expect("manual stays all on", 7, 0);
    printf(fails ? "\n%d FAILURE(S)\n" : "\nALL PASSED\n", fails);
    return fails ? EXIT_FAILURE : EXIT_SUCCESS;
}
