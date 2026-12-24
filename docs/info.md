## How it works

TraceCore is a small programmable processor built for driving pins with cycle-exact timing. Protocols such as UART, SPI and I2C are written as firmware for its custom 16-bit ISA instead of being fixed in hardware.

The core is a 2-stage pipeline (fetch | decode+execute) with 8 general registers. Every instruction has a fixed, documented cycle count: 1 cycle for most instructions, 2 for a taken branch or jump, and exactly n cycles for `WAIT n`. Because of this, bit timing is set exactly by the program.

Programs are loaded at run time over SPI (mode 0, MSB first, 16-bit words) on `uio[1]` SCK, `uio[2]` CS_N and `uio[3]` MOSI. While CS_N is low the core is held in reset; when CS_N rises it runs the program from address 0. The memory holds 128 instructions and keeps its contents across `rst_n`.

## How to test

1. Set the clock to 50 MHz and pulse `rst_n` low.
2. Assemble a program with `tools/tracecore.py` (for example `firmware/uart_loop.s`) and send its words over SPI with SCK at most 6.25 MHz (clk/8).
3. For the UART demo, connect a UART receiver (115200 8N1) or a logic analyzer to `uo[0]`. You should see `U` repeated.
4. `uio[0]` (HALTED) stays low while the program runs.

## External hardware

A logic analyzer or USB-UART adapter on `uo[0]`.
