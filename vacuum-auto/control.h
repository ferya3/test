/*
 * منطق کنترل جاروبرقی سه‌موتوره — بدون وابستگی به سخت‌افزار
 * (همین فایل هم روی ATtiny13A اجرا می‌شود و هم روی کامپیوتر برای تست)
 *
 * حالت دستی : هر سه موتور روشن
 * حالت خودکار: همیشه دو موتور روشن، یکی ۵ دقیقه استراحت؛ نوبتی ۰ ← ۱ ← ۲ ← ۰ ...
 *
 * زمان‌ها بر حسب «تیک» هستند؛ هر تیک = 8ms (125 تیک در ثانیه)
 */
#ifndef CONTROL_H
#define CONTROL_H

#include <stdint.h>

#define TICK_HZ      125u
#define SEC(s)       ((uint16_t)((s) * TICK_HZ))

#ifndef REST_TIME
#define REST_TIME    SEC(300)   /* ۵ دقیقه استراحت هر موتور (حداکثر ~۸.۵ دقیقه در uint16) */
#endif
#define OVERLAP_TIME SEC(2)     /* موتور جدید اول روشن، ۲ ثانیه بعد قبلی خاموش (افت مکش نداریم) */
#define STAGGER_TIME SEC(0.7)   /* روشن‌شدن پله‌ای موتورها در شروع، تا فیوز/کلید نپرد */
#define DEBOUNCE_N   6u         /* ۶ تیک = ۴۸ms پایداری دکمه */

#define ALL_MOTORS   0x07u      /* بیت ۰،۱،۲ = موتور ۱،۲،۳ */

enum { ST_STARTUP, ST_MANUAL, ST_AUTO_RUN, ST_AUTO_OVERLAP };

typedef struct {
    uint8_t  state;
    uint8_t  motors;   /* خروجی: بیت‌های موتور روشن */
    uint8_t  led;      /* خروجی: ۱ = حالت خودکار */
    uint8_t  rest;     /* شماره موتوری که استراحت می‌کند (۰..۲) */
    uint16_t timer;    /* تیک‌های باقی‌مانده تا قدم بعد */
    uint8_t  btn_stable, btn_cnt;
} ctrl_t;

static void ctrl_init(ctrl_t *c)
{
    c->state = ST_STARTUP;
    c->motors = 0x01;           /* موتور ۱ همین الان، بقیه پله‌ای */
    c->led = 0;
    c->rest = 0;
    c->timer = STAGGER_TIME;
    c->btn_stable = 0;
    c->btn_cnt = 0;
}

/* هر 8ms یک‌بار صدا زده می‌شود. btn_down = ۱ یعنی دکمه فشرده است (خام، بدون دیبانس) */
static void ctrl_tick(ctrl_t *c, uint8_t btn_down)
{
    uint8_t pressed = 0;

    /* --- دیبانس دکمه --- */
    if (btn_down != c->btn_stable) {
        if (++c->btn_cnt >= DEBOUNCE_N) {
            c->btn_stable = btn_down;
            c->btn_cnt = 0;
            pressed = btn_down;          /* فقط لبه‌ی فشردن */
        }
    } else {
        c->btn_cnt = 0;
    }

    if (c->timer) c->timer--;

    switch (c->state) {
    case ST_STARTUP:                     /* دکمه در این ۱.۴ ثانیه نادیده گرفته می‌شود */
        if (c->timer == 0) {
            c->motors = (uint8_t)((c->motors << 1) | 1);
            if (c->motors == ALL_MOTORS) c->state = ST_MANUAL;
            else c->timer = STAGGER_TIME;
        }
        break;

    case ST_MANUAL:
        if (pressed) {                   /* ورود به خودکار: موتور ۱ اول استراحت می‌کند */
            c->rest = 0;
            c->motors = ALL_MOTORS & (uint8_t)~(1u << c->rest);
            c->timer = REST_TIME;
            c->led = 1;
            c->state = ST_AUTO_RUN;
        }
        break;

    case ST_AUTO_RUN:
        if (pressed) goto to_manual;
        if (c->timer == 0) {             /* استراحت تمام شد: موتور استراحت‌کرده روشن */
            c->motors = ALL_MOTORS;
            c->timer = OVERLAP_TIME;
            c->state = ST_AUTO_OVERLAP;
        }
        break;

    case ST_AUTO_OVERLAP:
        if (pressed) goto to_manual;
        if (c->timer == 0) {             /* حالا نفر بعدی می‌رود استراحت */
            if (++c->rest == 3) c->rest = 0;
            c->motors = ALL_MOTORS & (uint8_t)~(1u << c->rest);
            c->timer = REST_TIME;
            c->state = ST_AUTO_RUN;
        }
        break;
    }
    return;

to_manual:                               /* خروج از خودکار: هر سه روشن */
    c->motors = ALL_MOTORS;
    c->led = 0;
    c->state = ST_MANUAL;
}

#endif
