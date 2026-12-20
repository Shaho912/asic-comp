#!/usr/bin/env python3
"""TraceCore v0.1: assembler + cycle-accurate ISS (golden model for the RTL).

Timing contract (2-stage Fetch | Decode+Execute, sync-read imem):
  every instruction    1 cycle
  WAIT  n  (1..4095)   n cycles
  WAITX n  (1..4095)   16*n cycles
  BNZ taken / JMP      2 cycles (one flushed fetch)
  BNZ not taken        1 cycle
Pseudo-op: DELAY n -> WAIT, or WAITX+WAIT, totaling exactly n cycles.
BNZ offset is relative to the BNZ instruction's own address.

Usage:
  python3 tracecore.py                      run self-tests
  python3 tracecore.py prog.s -o prog.hex   assemble (one 16-bit word per line, for $readmemh)
  python3 tracecore.py prog.s --events ev.txt   also run ISS, dump "cycle pin value" per pin change
"""
import argparse
import re

OPS = {"NOP": 0x0, "SETI": 0x1, "ADDI": 0x2, "SHR": 0x3, "OUT": 0x4,
       "WAIT": 0x5, "BNZ": 0x6, "JMP": 0x7, "WAITX": 0x8, "HALT": 0xF}


def reg(tok):
    m = re.fullmatch(r"r([0-7])", tok.strip().lower())
    if not m:
        raise ValueError(f"bad register {tok!r}")
    return int(m.group(1))


def pin(tok):
    m = re.fullmatch(r"p([0-7])", tok.strip().lower())
    if not m:
        raise ValueError(f"bad pin {tok!r}")
    return int(m.group(1))


def expand_delay(n):
    """Split n cycles into WAIT / WAITX+WAIT whose cycle counts sum to exactly n."""
    if n < 1:
        raise ValueError(f"DELAY {n}: must be >= 1")
    if n <= 4095:
        return [f"WAIT {n}"]
    a, b = divmod(n, 16)
    if b == 0:
        a, b = a - 1, 16
    if a > 4095:
        raise ValueError(f"DELAY {n} too long")
    return [f"WAITX {a}", f"WAIT {b}"]


def assemble(src):
    """Two passes: collect labels/.equ and expand pseudo-ops, then encode."""
    syms, lines, addr = {}, [], 0
    for raw in src.splitlines():
        line = raw.split(";")[0].strip()
        if not line:
            continue
        m = re.match(r"(\w+):\s*(.*)", line)
        if m:
            syms[m.group(1)] = addr
            line = m.group(2).strip()
            if not line:
                continue
        if line.lower().startswith(".equ"):
            _, name, val = line.split(None, 2)
            syms[name] = eval(val, {}, syms)
            continue
        if line.upper().startswith("DELAY"):
            for sub in expand_delay(eval(line.split(None, 1)[1], {}, syms)):
                lines.append((addr, sub))
                addr += 1
            continue
        lines.append((addr, line))
        addr += 1

    def val(expr):
        return eval(expr, {}, syms)

    words = []
    for addr, line in lines:
        parts = line.split(None, 1)
        op = parts[0].upper()
        args = [a.strip() for a in parts[1].split(",")] if len(parts) > 1 else []
        if op not in OPS:
            raise ValueError(f"unknown op {op!r} at {addr}: {line}")
        w = OPS[op] << 12
        if op in ("SETI", "ADDI"):
            w |= reg(args[0]) << 9 | (val(args[1]) & 0xFF)
        elif op == "SHR":
            w |= reg(args[0]) << 9
        elif op == "OUT":
            w |= pin(args[0]) << 9 | reg(args[1]) << 6
        elif op in ("WAIT", "WAITX"):
            n = val(args[0])
            if not 1 <= n <= 4095:
                raise ValueError(f"{op} {n} out of range 1..4095 (use DELAY)")
            w |= n
        elif op == "BNZ":
            off = val(args[1]) - addr
            if not -128 <= off <= 127:
                raise ValueError("branch out of range")
            w |= reg(args[0]) << 9 | (off & 0xFF)
        elif op == "JMP":
            w |= val(args[0]) & 0xFFF
        words.append(w)
    return words


def sx8(x):
    return x - 256 if x & 0x80 else x


def run(prog, max_cycles=10_000_000, timeout_ok=False):
    """Execute. Returns (cycles, events), events = [(cycle, pin, value)] on each pin change.

    Pins reset to 0. An OUT takes effect at the cycle it executes. Addresses past
    the program read as HALT, like the RTL memory. With timeout_ok, a program that
    never halts stops at max_cycles instead of raising (for looping firmware).
    """
    r, pc, cyc, pins, ev = [0] * 8, 0, 0, 0, []
    while cyc < max_cycles:
        w = prog[pc] if pc < len(prog) else 0xF000
        op, rd, imm, imm12 = w >> 12, (w >> 9) & 7, w & 0xFF, w & 0xFFF
        if op == 0x0:
            cyc += 1; pc += 1
        elif op == 0x1:
            r[rd] = imm; cyc += 1; pc += 1
        elif op == 0x2:
            r[rd] = (r[rd] + sx8(imm)) & 0xFF; cyc += 1; pc += 1
        elif op == 0x3:
            r[rd] >>= 1; cyc += 1; pc += 1
        elif op == 0x4:
            p, v = rd, r[(w >> 6) & 7] & 1
            if ((pins >> p) & 1) != v:
                ev.append((cyc, p, v))
            pins = (pins & ~(1 << p)) | v << p
            cyc += 1; pc += 1
        elif op in (0x5, 0x8):
            if imm12 == 0:
                raise RuntimeError(f"WAIT 0 at pc={pc}")
            cyc += imm12 * (16 if op == 0x8 else 1); pc += 1
        elif op == 0x6:
            if r[rd]:
                pc += sx8(imm); cyc += 2
            else:
                pc += 1; cyc += 1
        elif op == 0x7:
            pc = imm12; cyc += 2
        elif op == 0xF:
            return cyc, ev
        else:
            raise RuntimeError(f"illegal op {op:x} at pc={pc}")
    if timeout_ok:
        return cyc, ev
    raise RuntimeError("max_cycles exceeded")


def uart_tx_src(P, byte=0x55):
    """UART TX 8N1, LSB first, on p0. P = bit period in cycles."""
    return f"""
.equ P {P}
      SETI r0, 0
      SETI r3, 1
      OUT  p0, r3        ; idle high
      SETI r1, {byte}
      SETI r2, 8
      OUT  p0, r0        ; start bit
      DELAY P-1
loop: OUT  p0, r1
      DELAY P-5
      SHR  r1
      ADDI r2, -1
      BNZ  r2, loop
      NOP                ; untaken BNZ is 1 cycle short; pad back to P
      OUT  p0, r3        ; stop bit
      DELAY P
      HALT
"""


def decode_uart(events, pin_id, period, nbits=8):
    """Sample mid-bit after the falling start edge, like a real receiver."""
    ev = [e for e in events if e[1] == pin_id]
    start = next(c for c, _, v in ev if v == 0)

    def level(t):
        cur = 0
        for c, _, v in ev:
            if c <= t:
                cur = v
        return cur

    assert level(start + period // 2) == 0, "start bit not low at midpoint"
    byte = sum(level(start + period * (i + 1) + period // 2) << i for i in range(nbits))
    assert level(start + period * (nbits + 1) + period // 2) == 1, "stop bit not high"
    return byte


def self_test():
    cases = [(60_000_000, 115_200), (60_000_000, 9_600), (100_000_000, 115_200)]
    for clk, baud in cases:
        P = round(clk / baud)
        for byte in (0x55, 0x00, 0xFF, 0xA3):
            prog = assemble(uart_tx_src(P, byte))
            _, ev = run(prog)
            start = next(c for c, _, v in ev if v == 0)
            for c, _, _ in ev:
                if c >= start:
                    assert (c - start) % P == 0, f"edge at {c} off the P grid"
            got = decode_uart(ev, 0, P)
            assert got == byte, f"sent {byte:#x}, decoded {got:#x}"
        print(f"PASS  clk={clk/1e6:.0f} MHz  baud={baud}  P={P}  words={len(prog)}")
    # JMP and taken BNZ cost 2 cycles
    assert run(assemble("JMP 1\nHALT"))[0] == 2
    assert run(assemble("SETI r1, 1\nBNZ r1, 3\nNOP\nHALT"))[0] == 3
    assert run(assemble("WAITX 2\nWAIT 3\nHALT"))[0] == 35
    print("PASS  timing rules")


def emit_rom(prog, depth, name="imem_rom"):
    """Synthesizable ROM with the same ports as imem.sv; unused words are HALT."""
    if len(prog) > depth:
        raise ValueError(f"program is {len(prog)} words, ROM depth is {depth}")
    aw = max(1, (depth - 1).bit_length())
    rows = "\n".join(f"            {aw}'d{i}: rdata <= 16'h{w:04x};" for i, w in enumerate(prog))
    return f"""/**
 * Generated by tracecore.py: program ROM, synchronous read, ports match imem.sv.
 * Stand-in until the loader and writable memory exist. Unused words are HALT.
 */
module {name} #(
    parameter  int DEPTH = {depth},
    localparam int AW    = $clog2(DEPTH)
) (
    input  logic          clk,
    input  logic          en,
    input  logic [AW-1:0] addr,
    output logic [15:0]   rdata
);

    always_ff @(posedge clk) begin
        if (en) begin
            case (addr)
{rows}
            default: rdata <= 16'hf000;
            endcase
        end
    end

endmodule
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?")
    ap.add_argument("-o", "--hex")
    ap.add_argument("--events")
    ap.add_argument("--rom", help="write a SystemVerilog ROM module")
    ap.add_argument("--depth", type=int, default=32)
    ap.add_argument("--cycles", type=int, help="stop ISS after N cycles (looping programs)")
    a = ap.parse_args()
    if not a.src:
        self_test()
        return
    prog = assemble(open(a.src).read())
    if a.hex:
        with open(a.hex, "w") as f:
            f.writelines(f"{w:04x}\n" for w in prog)
    if a.rom:
        with open(a.rom, "w") as f:
            f.write(emit_rom(prog, a.depth))
    if a.events:
        cycles, ev = run(prog, a.cycles or 10_000_000, timeout_ok=bool(a.cycles))
        with open(a.events, "w") as f:
            f.writelines(f"{c} {p} {v}\n" for c, p, v in ev)
        print(f"{'stopped' if a.cycles else 'halted'} at cycle {cycles}, {len(ev)} pin events")


if __name__ == "__main__":
    main()
