# TraceCore v0.3 — Core Specification

## 1. Overview

TraceCore is a small programmable processor for driving pins with cycle-exact timing. Programs (firmware) implement protocols such as UART, SPI and I2C. v0.2 is a single core with output pins only, plus an SPI program loader (§10).

| Parameter    | Value | Meaning |
|--------------|-------|---------|
| `IMEM_DEPTH` | 128   | instruction memory words (16 bits each), in flip-flops |
| `PC_W`       | 7     | `$clog2(IMEM_DEPTH)` |
| `NUM_PINS`   | 8     | output pins |
| Clock target | 50 MHz | ASIC (60 MHz later; timing has margin); 125 MHz on the Arty |

## 2. Interface

| Port            | Dir | Width | Description |
|-----------------|-----|-------|-------------|
| `clk`           | in  | 1     | clock |
| `rst_n`         | in  | 1     | synchronous, active-low reset |
| `pins_out`      | out | 8     | output pins (maps to `uo_out` on Tiny Tapeout) |
| `halted`        | out | 1     | 1 after a `HALT` executes |

On the chip, the instruction memory is written by the SPI loader (§10). For simulation and the FPGA, it can still be loaded with `$readmemh` from a `.hex` file produced by `tracecore.py`.

## 3. Architecture

Two pipeline stages:

```
        +---------+            +-------------------------------+
  pc -->|  IMEM   |--> ir ---->|  DX: decode, regfile read,    |--> pins_out
        | (sync   |  ir_valid  |      execute, writeback       |
        |  read)  |            |  wait counter, branch/flush   |
        +---------+            +-------------------------------+
          F stage                         DX stage
             ^                                 |
             +---- next_pc / stall / flush ----+
```

**F (fetch):** presents `pc` to IMEM. Each clock, if not stalled, `ir <= imem[pc]` and `pc <= next_pc`.

**DX (decode + execute):** decodes `ir`, reads the register file, and does everything else in the same cycle. That covers ALU work, pin writes, branch decisions, and the wait counter. Register writes happen at the end of the cycle.

### State elements

| Register   | Width | Purpose |
|------------|-------|---------|
| `pc`       | 8     | address being fetched |
| `ir`       | 16    | instruction in DX (output of the synchronous IMEM read) |
| `ir_valid` | 1     | 0 = bubble (after reset or a flush): DX does nothing |
| `regs[0:7]`| 8 × 8 | general registers; r0 is **not** hardwired to zero |
| `pins`     | 8     | pin output register, drives `pins_out` |
| `wait_cnt` | 16    | remaining WAIT cycles, 0 = idle |
| `halted`   | 1     | set by HALT |

### Hazards

Only one instruction is in DX at a time, and register writes land at the end of its cycle. That means the next instruction always reads the updated value, so **no forwarding or hazard unit is needed**.

### Invariant

The address of the instruction in DX is always `pc - 1`. This holds after sequential execution, flushes and stalls, and BNZ uses it to compute its target.

## 4. ISA

16-bit instructions. `op = ir[15:12]`. Fields marked `bank` select the pin bank: 0 = `p0..p7`, 1 = `od0..od3` (§11).

| op  | Mnemonic | Encoding                                          | Operation |
|-----|----------|---------------------------------------------------|-----------|
| 0x0 | `NOP`    | —                                                 | nothing |
| 0x1 | `SETI`   | `rd[11:9] imm8[7:0]`                              | `rd = imm8` |
| 0x2 | `ADDI`   | `rd[11:9] imm8[7:0]`                              | `rd = rd + sext(imm8)` (8-bit wrap) |
| 0x3 | `SHR`    | `rd[11:9]`, `ir[0] = 0`                           | `rd = rd >> 1` (logical) |
| 0x3 | `SHL`    | `rd[11:9]`, `ir[0] = 1`                           | `rd = rd << 1` (8-bit) |
| 0x4 | `OUT`    | `pin[11:9] rs[8:6] bank[5] bit[4:2]`              | bank 0: `uo[pin] = rs[bit]`; bank 1: od`pin` released if `rs[bit]`, else driven low |
| 0x5 | `WAIT`   | `n[11:0]`, n ≥ 1                                  | stall for n cycles |
| 0x6 | `BNZ`    | `rs[11:9] off8[7:0]`                              | if `rs != 0`: `pc = (pc-1) + sext(off8)` |
| 0x7 | `JMP`    | `addr[11:0]`                                      | `pc = addr` (low `PC_W` bits) |
| 0x8 | `WAITX`  | `n[11:0]`, n ≥ 1                                  | stall for 16·n cycles |
| 0x9 | `IN`     | `rd[11:9] pin[8:6] bank[5] mode[1:0] = 00`        | `rd = {7'b0, in}` |
| 0x9 | `INSL`   | same, `mode = 01`                                 | `rd = {rd[6:0], in}` (shift in from the right: MSB-first) |
| 0x9 | `INSR`   | same, `mode = 10`                                 | `rd = {in, rd[7:1]}` (shift in from the left: LSB-first) |
| 0x9 | `INA`    | `rd[11:9] bank[5] mode = 11`                      | bank 0: `rd = ui[7:0]`; bank 1: `rd = {4'b0, od pads[3:0]}` |
| 0xA | `WAITL`  | `pin[11:9] lvl[8] bank[5]`                        | stall until the pin reads `lvl` |
| 0xB | `BZ`     | `rs[11:9] off8[7:0]`                              | if `rs == 0`: `pc = (pc-1) + sext(off8)` |
| 0xF | `HALT`   | —                                                 | stop |
| other | —      | —                                                 | treated as `HALT` |

`in` is the selected input pin as the core sees it (after the synchronizers, §11). Unused encoding bits must be 0. Every v0.1 program encodes to the same words in v0.3.

Assembler syntax: `OUT p2, r1.7` drives bit 7 of r1 (`.bit` defaults to 0). `INA r1` reads `ui`, `INA r1, od` reads the od pads. `WAITL p0, 0` waits for `ui[0]` to read 0.

Assembler pseudo-op: `DELAY n` expands to `WAIT` or `WAITX`+`WAIT`, adding up to exactly n cycles.

## 5. Timing contract

This is what the RTL, ISS and testbench must all agree on.

| Instruction | Cycles |
|-------------|--------|
| NOP, SETI, ADDI, SHR, SHL, OUT, IN, INSL, INSR, INA, BNZ/BZ not taken | 1 |
| BNZ/BZ taken, JMP | 2 |
| WAIT n | n |
| WAITX n | 16·n |
| WAITL pin, lvl | 1 + the number of cycles before the pin reads `lvl` (1 if it already does) |

### Branch / JMP (flush)

While a taken branch is in DX, F has already fetched the next sequential instruction, which is wrong. At the clock edge:

- `pc <= target`
- `ir_valid <= 0`, so the wrongly fetched instruction becomes a bubble

The next cycle is the bubble while F fetches the target. That gives 2 cycles total.

### WAIT / WAITX (stall)

Let N be the total cycle count (n or 16·n).

| Condition in DX            | Action at the clock edge |
|----------------------------|--------------------------|
| `wait_cnt == 0` and N == 1 | nothing special: 1-cycle instruction |
| `wait_cnt == 0` and N > 1  | `wait_cnt <= N-1`, **stall** |
| `wait_cnt > 1`             | `wait_cnt <= wait_cnt-1`, **stall** |
| `wait_cnt == 1`            | `wait_cnt <= 0`, release (no stall) |

**Stall** means `pc`, `ir` and `ir_valid` hold their values, and IMEM's read enable is 0, so `ir` keeps showing the WAIT.

### OUT

`pins` updates at the clock edge that ends the OUT's cycle.

### Worked example

```
addr  program
0     SETI r1, 1
1     JMP  3
2     NOP          ; skipped
3     WAIT 3
4     OUT  p0, r1
5     HALT
```

| Cycle | pc | DX (`ir`)   | wait_cnt | Notes |
|-------|----|-------------|----------|-------|
| 0     | 1  | SETI        | 0        | r1 = 1 |
| 1     | 2  | JMP         | 0        | taken: pc ← 3, flush |
| 2     | 3  | (bubble)    | 0        | F fetches addr 3 |
| 3     | 4  | WAIT 3      | 0        | load wait_cnt ← 2, stall |
| 4     | 4  | WAIT 3      | 2        | wait_cnt ← 1, stall |
| 5     | 4  | WAIT 3      | 1        | release |
| 6     | 5  | OUT p0, r1  | 0        | pins[0] ← 1 at end of cycle |
| 7     | 6  | HALT        | 0        | halted ← 1 |

The ISS gives the same result: one pin event `(6, p0, 1)`, halting at cycle 7.

## 6. Reset

Synchronous and active-low. **Every flop is reset**, because ASIC flops power up random rather than 0.

| Register | Reset value |
|----------|-------------|
| `pc`, `regs`, `pins`, `wait_cnt`, `halted` | 0 |
| `ir_valid` | 0 |
| `ir` | don't care, since `ir_valid = 0` |

**Cycle numbering:** call the first rising edge with `rst_n == 1` edge E0. At E0, F loads `ir <= imem[0]`, `pc <= 1` and `ir_valid <= 1`. **Cycle 0 is the cycle right after E0**, and it executes instruction 0. A pin change from an OUT in cycle c first appears on `pins_out` after edge E(c+1).

## 7. HALT

When HALT is in DX: `halted <= 1`, and the core stalls permanently. `pc` and `ir` freeze and the pins keep their last values. Only reset leaves the HALT state.

## 8. Verification plan

1. **Golden-model diff:** the testbench loads `prog.hex`, records `(cycle, pin, value)` on every `pins_out` change, and compares the result line by line with `tracecore.py --events`.
2. **Directed tests:** one small program per instruction, plus edge cases such as WAIT 1, WAIT 2, WAITX, a back-to-back taken branch, and a branch right after a WAIT.
3. **Random programs:** generated programs, each diffed against the ISS.
4. **Assertions (SVA):**
   - A taken BNZ or JMP is always followed by exactly one bubble.
   - `wait_cnt` never underflows.
   - Once `halted` rises, `pc` and `pins` never change until reset.
   - No X on `pins_out` after reset.
5. **Gate-level simulation** of the Tiny Tapeout netlist, running the same tests.

## 9. Out of scope for v0.3

`MEASURE` and a free-running timebase, the capture FIFO, logic ops (AND/XOR), program readback over SPI, and a second lane.

## 10. Program loader (SPI target)

The chip loses its program when it is deselected or powered down, so the host (the RP2350 on the demo board) writes the program over SPI after every power-up.

### Chip pins

| Pin        | Dir | Function |
|------------|-----|----------|
| `uo[7:0]`  | out | core `pins_out[7:0]` |
| `uio[0]`   | out | `halted` |
| `uio[1]`   | in  | `SCK`: SPI clock from the host |
| `uio[2]`   | in  | `CS_N`: chip select, active low |
| `uio[3]`   | in  | `MOSI`: data from the host |
| `uio[7:4]` | in  | unused (reserved) |
| `ui[7:0]`  | in  | unused for now, reserved for protocol inputs (`IN`, `WAIT.EDGE`) |

`uio_oe = 8'b0000_0001`. The loader uses the `uio` pins so that all 8 `ui` pins stay free for protocols.

### Protocol

- **SPI mode 0:** `SCK` idles low, and MOSI is sampled on the **rising** edge of SCK. Data goes **MSB first**.
- A transfer is `CS_N` low, then N × 16 bits, then `CS_N` high.
- Each group of 16 bits is one instruction word. Word *i* of the transfer is written to `imem[i]`, starting at 0 for every transfer.
- Words past `IMEM_DEPTH - 1` are ignored.
- If `CS_N` rises in the middle of a word, that partial word is dropped.

### Core control

- **While `CS_N` is low, the core is held in reset** (`core_rst_n = rst_n & cs_n_sync`). Its pins go to 0.
- **When `CS_N` rises, the core comes out of reset and starts at address 0.** Because `CS_N` passes through the 2-flop synchronizer, the core's reset releases 2 `clk` edges after `CS_N` is sampled high, so E0 (§6) is the **third** rising `clk` edge after `CS_N` rises. After an `rst_n` release (with `CS_N` high), E0 is the first rising edge, as before.
- The chip's `rst_n` resets the loader and the core, but **not the memory contents**. Pulsing `rst_n` restarts the loaded program without reloading it.
- After power-up the memory holds random data, so the host must load a program before releasing the core.

### Clocking (one clock domain)

`SCK`, `CS_N` and `MOSI` are asynchronous to `clk`. They are **not** used as clocks. Instead:

1. Each input passes through a 2-flop synchronizer clocked by `clk`.
2. A rising edge of SCK is detected in the `clk` domain (`sck_q == 1 && sck_qq == 0`).
3. On that edge, the synchronized MOSI is shifted into a 16-bit register. After 16 bits, the word is written to memory and the address increments.

This keeps the entire chip on one clock, which is simpler for timing and avoids clock-domain crossing bugs. The cost is a speed limit: **SCK must be at most `clk / 8`** (6.25 MHz at 50 MHz). A 256-byte program then loads in well under a millisecond.

Because MOSI and SCK go through synchronizers of the same length, the sampled MOSI bit lines up with the SCK edge it belongs to. The host must keep MOSI stable for at least 2 `clk` cycles around each SCK rising edge, which mode 0 at `clk / 8` gives automatically.

### Instruction memory (`imem_ram`)

Flip-flop based, `IMEM_DEPTH × 16`, no reset on the contents.

| Port    | Dir | Width | Description |
|---------|-----|-------|-------------|
| `clk`   | in  | 1     | |
| `en`    | in  | 1     | read enable (from the core) |
| `addr`  | in  | AW    | read address (from the core) |
| `rdata` | out | 16    | synchronous read: `rdata <= mem[addr]` when `en` |
| `we`    | in  | 1     | write enable (from the loader) |
| `waddr` | in  | AW    | write address |
| `wdata` | in  | 16    | write data |

The read port is identical to `imem.sv`, so the core does not change. Writes only happen while the core is in reset, so a read and a write never collide.

### Verification

- **Directed:** load the UART program over SPI in cocotb, release CS, and diff pin events against the ISS, which is the same test as today but with a real load.
- **Edge cases:** CS released mid-word, a program longer than `IMEM_DEPTH`, two loads back to back (the second must fully replace the first where it overlaps), and `rst_n` pulsed after a load (the program must restart without reloading).
- **Assertions:** `we` only while the core is in reset, and `waddr < IMEM_DEPTH` whenever `we`.

## 11. Inputs and open-drain pins (v0.3)

### Pin banks

| Name       | Pads        | OUT                                   | IN / WAITL read |
|------------|-------------|---------------------------------------|-----------------|
| `p0..p7`   | `uo[n]`, `ui[n]` | drives `uo[n]` (push-pull)       | `ui[n]` |
| `od0..od3` | `uio[4+n]`  | 0 = drive low, 1 = release (open-drain) | the pad itself |

Open-drain pins are for I2C and similar buses: the chip only ever pulls low or lets go, and an external pull-up makes the line high. On the chip, `uio_out[7:4] = 0` and `uio_oe[7:4] = ~od_release[3:0]`. After reset, all od pins are **released**. Reading an od pin returns the real pad level, so it reads 0 when the chip or another device pulls the line low (I2C ACK, clock stretching, arbitration).

The core computes an od read as `od_release[n] & pins_in[8+n]`: its own pull-down shows up immediately, while other devices are seen through the synchronizer. After **releasing** an od pin, wait at least 3 cycles before reading it, because the real pad needs time to rise (pull-up) and pass through the synchronizer. Real I2C timing is far slower than this anyway.

Event and stimulus files number the pins 0..7 for `p0..p7` and 8..11 for `od0..od3`. For od outputs, the logged value is 1 for released and 0 for driven low.

### Synchronization and timing

`ui[7:0]` and `uio_in[7:4]` pass through 2-flop synchronizers in the wrapper before reaching the core's `pins_in[11:0]`. The core, the ISS and the timing contract all work on `pins_in`:

- An `IN` or `WAITL` in cycle c reads `pins_in` during cycle c.
- A pad change that meets setup at rising edge E(k) appears on `pins_in` after E(k+1), so it is first visible in **cycle k+1**.

This fixed 2-edge latency is the same every time, so programs see a deterministic delay. Because external signals are asynchronous, the exact cycle a change is first seen can vary by 1 depending on where it falls relative to the clock. Firmware should sample near the middle of a bit, which is the normal practice anyway.

### WAITL

WAITL holds the pipeline (like WAIT) while the pin does not read `lvl`. In the first cycle the pin reads `lvl`, it completes, and the next instruction executes in the following cycle. To wait for an edge, use two: `WAITL p1, 0` then `WAITL p1, 1` waits for a rising edge. There is no timeout. If the level never comes, the core waits until reset or a new SPI load.

### Core interface additions

| Port         | Dir | Width | Description |
|--------------|-----|-------|-------------|
| `pins_in`    | in  | 12    | synchronized inputs: `[7:0]` = ui, `[11:8]` = od pads (`uio_in[7:4]`) |
| `od_release` | out | 4     | 1 = released, 0 = driving low; reset value `4'b1111` |

### Example: UART receive (LSB first, from `ui[0]`)

```
      SETI r1, 0
      SETI r2, 8
      WAITL p0, 0        ; start bit first seen in cycle s
      DELAY P + P//2 - 1 ; first sample at s + 1.5P, the middle of bit 0
loop: INSR r1, p0        ; shift the bit in from the left
      DELAY P-4          ; INSR + DELAY + ADDI + taken BNZ = P cycles
      ADDI r2, -1
      BNZ  r2, loop
```

The ISS self-test runs this against generated UART waveforms at several baud rates and start times, and receives every byte correctly.

### Example: SPI controller bit, mode 0, MSB first

```
bit:  OUT  p2, r1.7      ; MOSI = MSB of the transmit byte
      OUT  p1, r3        ; SCK high (r3 = 1)
      INSL r4, p0        ; shift MISO into the receive byte
      SHL  r1
      OUT  p1, r0        ; SCK low (r0 = 0)
      ADDI r2, -1
      BNZ  r2, bit
```

Add `DELAY`s between the steps to set the SCK rate.
