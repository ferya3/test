MCU     = attiny13a
F_CPU   = 1200000UL
CFLAGS  = -mmcu=$(MCU) -DF_CPU=$(F_CPU) -Os -Wall -Wextra -std=gnu99
PROG    = usbasp

all: vacuum.hex size

vacuum.elf: main.c control.h
	avr-gcc $(CFLAGS) -o $@ main.c

vacuum.hex: vacuum.elf
	avr-objcopy -O ihex -R .eeprom $< $@

size: vacuum.elf
	avr-size --mcu=$(MCU) -C $<

# فیوزها همان پیش‌فرض کارخانه‌اند (9.6MHz/8)، فقط اگر قبلاً عوضشان کرده‌اید:
fuses:
	avrdude -c $(PROG) -p t13 -B 10 -U lfuse:w:0x6A:m -U hfuse:w:0xFF:m

flash: vacuum.hex
	avrdude -c $(PROG) -p t13 -B 10 -U flash:w:vacuum.hex:i

test:
	gcc -Wall -Wextra -std=c99 -o test/sim test/sim.c && ./test/sim

clean:
	rm -f vacuum.elf vacuum.hex test/sim

.PHONY: all size fuses flash test clean
