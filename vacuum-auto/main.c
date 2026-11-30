/*
 * ATtiny13A — کنترل خودکار سه موتور جاروبرقی
 *
 *              ATtiny13A                      (مطابق PCB در پوشه‌ی pcb/)
 *            +----u----+
 *   RESET  1 |PB5   VCC| 8  +5V
 *   LED    2 |PB3   PB2| 7  -> ULN2003 IN1 -> رله K1 (موتور ۱)
 *   BUTTON 3 |PB4   PB1| 6  -> ULN2003 IN2 -> رله K2 (موتور ۲)
 *   GND    4 |GND   PB0| 5  -> ULN2003 IN3 -> رله K3 (موتور ۳)
 *            +---------+
 *
 * کلاک: اسیلاتور داخلی 9.6MHz با تقسیم ۸ (فیوز پیش‌فرض کارخانه) = 1.2MHz
 */
#define F_CPU 1200000UL

#include <avr/io.h>
#include <avr/interrupt.h>
#include <avr/sleep.h>
#include <avr/wdt.h>
#include "control.h"

#define MOTOR_PINS ((1 << PB0) | (1 << PB1) | (1 << PB2))
#define LED_PIN    PB3
#define BTN_PIN    PB4

static volatile uint8_t tick8;

/* Timer0 CTC: 1.2MHz / 64 / 150 = 125Hz  => هر 8ms یک وقفه */
ISR(TIM0_COMPA_vect)
{
    tick8++;
}

int main(void)
{
    static ctrl_t c;
    uint8_t last = 0, m;

    wdt_enable(WDTO_1S);                       /* اگر برنامه گیر کرد، ریست می‌شود */

    DDRB  = MOTOR_PINS | (1 << LED_PIN);       /* خروجی‌ها؛ در ابتدا همه صفر = موتورها خاموش */
    PORTB = (1 << BTN_PIN);                    /* پول‌آپ داخلی برای دکمه */

    TCCR0A = (1 << WGM01);                     /* CTC */
    OCR0A  = 150 - 1;
    TCCR0B = (1 << CS01) | (1 << CS00);        /* prescaler 64 */
    TIMSK0 = (1 << OCIE0A);

    set_sleep_mode(SLEEP_MODE_IDLE);
    ctrl_init(&c);
    sei();

    for (;;) {
        while (last != tick8) {                /* خواندن ۸ بیتی اتمیک است */
            last++;
            ctrl_tick(&c, !(PINB & (1 << BTN_PIN)));
            m = c.motors;                      /* موتور۱→PB2، موتور۲→PB1، موتور۳→PB0 (مسیر ساده‌تر روی PCB) */
            PORTB = (uint8_t)((1 << BTN_PIN)
                  | ((m & 1) << PB2) | (m & (1 << PB1)) | ((m >> 2) & 1)
                  | (c.led ? (1 << LED_PIN) : 0));
        }
        wdt_reset();
        sleep_mode();                          /* تا وقفه‌ی بعدی بخواب */
    }
}
