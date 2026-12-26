#!/usr/bin/env python3
"""TraceCore v0.3: assembler + cycle-accurate ISS (golden model for the RTL).

Timing contract (2-stage Fetch | Decode+Execute, sync-read imem):
  every instruction    1 cycle
  WAIT  n  (1..4095)   n cycles
  WAITX n  (1..4095)   16*n cycles
  WAITL pin, lvl       1 + (cycles until the pin reads lvl); 1 if it already does
  BNZ/BZ taken, JMP    2 cycles (one flushed fetch)
  BNZ/BZ not taken     1 cycle
Pseudo-op: DELAY n -> WAIT, or WAITX+WAIT, totaling exactly n cycles.
Branch offsets are relative to the branch instruction's own address.

Pins (see docs/spec.md §11):
  p0..p7    OUT drives uo[n] (push-pull); IN/WAITL read ui[n]
  od0..od3  open-drain on uio[4+n]: OUT 0 = drive low, OUT 1 = release;
            IN/WAITL read the pad (low if the chip or anything outside pulls it low)
  The ISS sees inputs as the core sees them, i.e. after the 2-flop synchronizers.
  Event and stimulus pin numbers: 0..7 = p0..p7, 8..11 = od0..od3.

Usage:
  python3 tracecore.py                          run self-tests
  python3 tracecore.py prog.s -o prog.hex       assemble (one word per line, for $readmemh)
  python3 tracecore.py prog.s --events ev.txt   also run ISS, dump "cycle pin value" per change
  python3 tracecore.py prog.s --inputs in.txt --events ev.txt
                                                drive inputs from "cycle pin value" lines
"""
import argparse
import bisect
import re

OPS = {"NOP": 0x0, "SETI": 0x1, "ADDI": 0x2, "SHR": 0x3, "SHL": 0x3, "OUT": 0x4,
       "WAIT": 0x5, "BNZ": 0x6, "JMP": 0x7, "WAITX": 0x8, "IN": 0x9, "INSL": 0x9,
       "INSR": 0x9, "INA": 0x9, "WAITL": 0xA, "BZ": 0xB, "HALT": 0xF}
IN_MODE = {"IN": 0, "INSL": 1, "INSR": 2, "INA": 3}
NUM_OD = 4


def reg(tok):
    m = re.fullmatch(r"r([0-7])", tok.strip().lower())
    if not m:
        raise ValueError(f"bad register {tok!r}")
    return int(m.group(1))


def reg_bit(tok):
    """'r1' -> (1, 0); 'r1.7' -> (1, 7)."""
    m = re.fullmatch(r"r([0-7])(?:\.([0-7]))?", tok.strip().lower())
    if not m:
        raise ValueError(f"bad register/bit {tok!r}")
    return int(m.group(1)), int(m.group(2) or 0)


def pin(tok):
    """'p3' -> (bank 0, 3); 'od1' -> (bank 1, 1)."""
    t = tok.strip().lower()
    m = re.fullmatch(r"p([0-7])", t)
    if m:
        return 0, int(m.group(1))
    m = re.fullmatch(r"od([0-3])", t)
    if m:
        return 1, int(m.group(1))
    raise ValueError(f"bad pin {tok!r}")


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
        elif op in ("SHR", "SHL"):
            w |= reg(args[0]) << 9 | (1 if op == "SHL" else 0)
        elif op == "OUT":
            bank, n = pin(args[0])
            r, b = reg_bit(args[1])
            w |= n << 9 | r << 6 | bank << 5 | b << 2
        elif op in ("WAIT", "WAITX"):
            n = val(args[0])
            if not 1 <= n <= 4095:
                raise ValueError(f"{op} {n} out of range 1..4095 (use DELAY)")
            w |= n
        elif op in ("BNZ", "BZ"):
            off = val(args[1]) - addr
            if not -128 <= off <= 127:
                raise ValueError("branch out of range")
            w |= reg(args[0]) << 9 | (off & 0xFF)
        elif op == "JMP":
            w |= val(args[0]) & 0xFFF
        elif op in IN_MODE:
            if op == "INA":
                bank, n = (1, 0) if len(args) > 1 and args[1].lower() == "od" else (0, 0)
            else:
                bank, n = pin(args[1])
            w |= reg(args[0]) << 9 | n << 6 | bank << 5 | IN_MODE[op]
        elif op == "WAITL":
            bank, n = pin(args[0])
            lvl = val(args[1])
            if lvl not in (0, 1):
                raise ValueError("WAITL level must be 0 or 1")
            w |= n << 9 | lvl << 8 | bank << 5
        words.append(w)
    return words


def sx8(x):
    return x - 256 if x & 0x80 else x


class Inputs:
    """Input levels as the core sees them. events: (cycle, pin, value), pin 0..7 = ui,
    8..11 = something outside pulling od0..od3 (0 = pulls low, 1 = lets go).
    Defaults: ui = 0, od pads pulled up (1)."""

    def __init__(self, events=()):
        self.t = {p: [] for p in range(8 + NUM_OD)}
        self.v = {p: [] for p in range(8 + NUM_OD)}
        for c, p, v in sorted(events):
            self.t[p].append(c)
            self.v[p].append(v)

    def ext(self, p, c):
        i = bisect.bisect_right(self.t[p], c) - 1
        return self.v[p][i] if i >= 0 else (1 if p >= 8 else 0)

    def next_change(self, p, c):
        """First event time > c for pin p, or None."""
        i = bisect.bisect_right(self.t[p], c)
        return self.t[p][i] if i < len(self.t[p]) else None


def run(prog, max_cycles=10_000_000, timeout_ok=False, inputs=(), state=None):
    """Execute. Returns (cycles, events), events = [(cycle, pin, value)] on each output
    change (pins 0..7 = uo, 8..11 = od release, 1 = released).

    Pins reset to 0 and od pins to released. An OUT takes effect at the cycle it
    executes. Addresses past the program read as HALT, like the RTL memory. With
    timeout_ok, a program that never halts stops at max_cycles instead of raising.
    If state is a dict, it receives the final registers and pins.
    """
    inp = inputs if isinstance(inputs, Inputs) else Inputs(inputs)
    r, pc, cyc, pins, ev = [0] * 8, 0, 0, 0, []
    od_rel = (1 << NUM_OD) - 1

    def pad(bank, n, c):
        if bank == 0:
            return inp.ext(n, c)
        return ((od_rel >> n) & 1) & inp.ext(8 + n, c)

    def done(c):
        if state is not None:
            state.update(regs=list(r), pins=pins, od_release=od_rel, pc=pc)
        return c, ev

    while cyc < max_cycles:
        w = prog[pc] if pc < len(prog) else 0xF000
        op, rd, imm, imm12 = w >> 12, (w >> 9) & 7, w & 0xFF, w & 0xFFF
        rs, bank, bit = (w >> 6) & 7, (w >> 5) & 1, (w >> 2) & 7
        if op == 0x0:
            cyc += 1; pc += 1
        elif op == 0x1:
            r[rd] = imm; cyc += 1; pc += 1
        elif op == 0x2:
            r[rd] = (r[rd] + sx8(imm)) & 0xFF; cyc += 1; pc += 1
        elif op == 0x3:
            r[rd] = (r[rd] << 1) & 0xFF if w & 1 else r[rd] >> 1
            cyc += 1; pc += 1
        elif op == 0x4:
            v = (r[rs] >> bit) & 1
            if bank == 0:
                if ((pins >> rd) & 1) != v:
                    ev.append((cyc, rd, v))
                pins = (pins & ~(1 << rd)) | v << rd
            else:
                n = rd & 3
                if ((od_rel >> n) & 1) != v:
                    ev.append((cyc, 8 + n, v))
                od_rel = (od_rel & ~(1 << n)) | v << n
            cyc += 1; pc += 1
        elif op in (0x5, 0x8):
            if imm12 == 0:
                raise RuntimeError(f"WAIT 0 at pc={pc}")
            cyc += imm12 * (16 if op == 0x8 else 1); pc += 1
        elif op in (0x6, 0xB):
            if (r[rd] != 0) == (op == 0x6):
                pc += sx8(imm); cyc += 2
            else:
                pc += 1; cyc += 1
        elif op == 0x7:
            pc = imm12; cyc += 2
        elif op == 0x9:
            n, mode = rs, w & 3
            if mode == 3:
                if bank == 0:
                    v = sum(inp.ext(i, cyc) << i for i in range(8))
                else:
                    v = sum(pad(1, i, cyc) << i for i in range(NUM_OD))
                r[rd] = v
            else:
                p = pad(bank, n & (7 if bank == 0 else 3), cyc)
                r[rd] = [p, ((r[rd] << 1) | p) & 0xFF, (p << 7) | (r[rd] >> 1)][mode]
            cyc += 1; pc += 1
        elif op == 0xA:
            n, lvl = rd & (7 if bank == 0 else 3), (w >> 8) & 1
            c = cyc
            ext_pin = n if bank == 0 else 8 + n
            while pad(bank, n, c) != lvl:
                nxt = inp.next_change(ext_pin, c)
                if nxt is None or nxt >= max_cycles:
                    if timeout_ok:
                        return done(max_cycles)
                    raise RuntimeError(f"WAITL at pc={pc} never satisfied")
                c = nxt
            cyc = c + 1; pc += 1
        elif op == 0xF:
            return done(cyc)
        else:
            raise RuntimeError(f"illegal op {op:x} at pc={pc}")
    if timeout_ok:
        return done(cyc)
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


def uart_rx_src(P):
    """UART RX 8N1, LSB first, from ui[0] into r1; then shows r1 on uo[7:0]."""
    return f"""
.equ P {P}
      SETI r1, 0
      SETI r2, 8
      WAITL p0, 0        ; start bit seen in cycle s
      DELAY P + P//2 - 1 ; first sample at s + 1.5P, the middle of bit 0
loop: INSR r1, p0
      DELAY P-4
      ADDI r2, -1
      BNZ  r2, loop
      OUT p0, r1.0
      OUT p1, r1.1
      OUT p2, r1.2
      OUT p3, r1.3
      OUT p4, r1.4
      OUT p5, r1.5
      OUT p6, r1.6
      OUT p7, r1.7
      HALT
"""


def uart_waveform(byte, P, start, pin_id=0):
    """Input events for one 8N1 frame starting (falling edge) at cycle start."""
    ev = [(start, pin_id, 0)]
    for i in range(8):
        ev.append((start + P * (i + 1), pin_id, (byte >> i) & 1))
    ev.append((start + P * 9, pin_id, 1))
    return [(0, pin_id, 1)] + ev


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
        print(f"PASS  TX  clk={clk/1e6:.0f} MHz  baud={baud}  P={P}  words={len(prog)}")

    assert run(assemble("JMP 1\nHALT"))[0] == 2
    assert run(assemble("SETI r1, 1\nBNZ r1, 3\nNOP\nHALT"))[0] == 3
    assert run(assemble("WAITX 2\nWAIT 3\nHALT"))[0] == 35
    assert run(assemble("SETI r1, 0\nBZ r1, 4\nNOP\nNOP\nHALT"))[0] == 3
    assert run(assemble("SETI r1, 1\nBZ r1, 4\nNOP\nNOP\nHALT"))[0] == 4
    assert run(assemble("WAITL p0, 1\nHALT"), inputs=[(10, 0, 1)])[0] == 11
    assert run(assemble("WAITL p0, 0\nHALT"))[0] == 1
    print("PASS  timing rules (JMP, BNZ, BZ, WAITX, WAITL)")

    st = {}
    run(assemble("SETI r1, 0x81\nSHL r1\nSETI r2, 0x81\nSHR r2\nHALT"), state=st)
    assert st["regs"][1] == 0x02 and st["regs"][2] == 0x40
    st = {}
    src = "INA r0\nIN r1, p2\nSETI r2, 0\nINSL r2, p1\nINSL r2, p2\nSETI r3, 0\nINSR r3, p2\nHALT"
    run(assemble(src), inputs=[(0, 2, 1), (0, 7, 1)], state=st)
    assert st["regs"][:4] == [0x84, 1, 0b01, 0x80], st["regs"]
    _, ev = run(assemble("SETI r1, 0x80\nOUT p5, r1.7\nOUT p6, r1.6\nHALT"))
    assert ev == [(1, 5, 1)]
    print("PASS  IN/INSL/INSR/INA, SHL/SHR, OUT bit select")

    st = {}
    src = """SETI r0, 0
             SETI r3, 1
             OUT od0, r0    ; drive low
             IN r1, od0
             OUT od0, r3    ; release
             IN r2, od0
             IN r4, od0     ; outside pulls low from cycle 6
             INA r5, od
             HALT"""
    _, ev = run(assemble(src), inputs=[(6, 8, 0)], state=st)
    assert st["regs"][1] == 0 and st["regs"][2] == 1 and st["regs"][4] == 0, st["regs"]
    assert st["regs"][5] == 0b1110, st["regs"]
    assert ev == [(2, 8, 0), (4, 8, 1)], ev
    print("PASS  open-drain pins")

    for clk, baud in cases:
        P = round(clk / baud)
        for byte in (0x55, 0x00, 0xFF, 0xA3, 0x5C):
            for start in (37, 1000, 12345):
                st = {}
                _, ev = run(assemble(uart_rx_src(P)), inputs=uart_waveform(byte, P, start), state=st)
                assert st["regs"][1] == byte, f"RX P={P} start={start}: {st['regs'][1]:#x} != {byte:#x}"
                assert st["pins"] == byte
        print(f"PASS  RX  clk={clk/1e6:.0f} MHz  baud={baud}  P={P}")


def read_events(path):
    out = []
    for line in open(path):
        if line.strip() and not line.startswith("#"):
            c, p, v = (int(x) for x in line.split())
            out.append((c, p, v))
    return out


def emit_rom(prog, depth, name="imem_rom"):
    """Synthesizable ROM with the same ports as imem.sv; unused words are HALT."""
    if len(prog) > depth:
        raise ValueError(f"program is {len(prog)} words, ROM depth is {depth}")
    aw = max(1, (depth - 1).bit_length())
    rows = "\n".join(f"            {aw}'d{i}: rdata <= 16'h{w:04x};" for i, w in enumerate(prog))
    return f"""/**
 * Generated by tracecore.py: program ROM, synchronous read, ports match imem.sv.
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
    ap.add_argument("--inputs", help='input stimulus file, "cycle pin value" per line')
    ap.add_argument("--rom", help="write a SystemVerilog ROM module")
    ap.add_argument("--depth", type=int, default=128)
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
        inputs = read_events(a.inputs) if a.inputs else ()
        cycles, ev = run(prog, a.cycles or 10_000_000, timeout_ok=bool(a.cycles), inputs=inputs)
        with open(a.events, "w") as f:
            f.writelines(f"{c} {p} {v}\n" for c, p, v in ev)
        print(f"{'stopped' if a.cycles else 'halted'} at cycle {cycles}, {len(ev)} pin events")


if __name__ == "__main__":
    main()
