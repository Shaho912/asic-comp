## How it works

TraceCore is a small programmable processor built for driving pins with cycle-exact timing. Protocols such as UART, SPI and I2C are written as firmware for its custom 16-bit ISA instead of being fixed in hardware.

The core is a 2-stage pipeline (fetch | decode+execute) with 8 general registers. Every instruction has a fixed, documented cycle count: 1 cycle for most instructions, 2 for a taken branch or jump, and exactly n cycles for `WAIT n`. Because of this, bit timing is set exactly by the program.

This first version runs a built-in demo program from ROM: it sends `0x55` (`U`) over UART on `uo[0]` repeatedly at 115200 baud (50 MHz clock).

## How to test

1. Set the clock to 50 MHz and pulse `rst_n` low.
2. Connect a UART receiver (115200 8N1) or a logic analyzer to `uo[0]`. You should see `U` repeated.
3. `uio[0]` (HALTED) stays low while the program runs.

## External hardware

A logic analyzer or USB-UART adapter on `uo[0]`.
