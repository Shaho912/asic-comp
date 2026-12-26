# SPDX-License-Identifier: Apache-2.0
"""Load firmware/uart_loop.s over SPI (spec §10), then compare every uo_out
change, cycle for cycle, against the ISS (tools/tracecore.py).
Runs on RTL and on the gate-level netlist (GATES=yes)."""

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import tracecore  # noqa: E402

PROGRAM = ROOT / "firmware" / "uart_loop.s"
CYCLES = 20_000
P = 434
SCK_HALF = 4                  # clk cycles per SCK half-period -> SCK = clk/8
SCK, CS_N, MOSI = 1, 2, 3     # uio_in bit positions
SYNC_LATENCY = 2              # CS_N synchronizer stages before the core leaves reset


def set_uio(dut, sck, cs_n, mosi):
    dut.uio_in.value = (sck << SCK) | (cs_n << CS_N) | (mosi << MOSI)


async def spi_load(dut, words):
    """CS_N low, words MSB first in SPI mode 0, CS_N high. Returns at a falling
    edge right after CS_N rises."""
    await FallingEdge(dut.clk)
    set_uio(dut, 0, 0, 0)
    await ClockCycles(dut.clk, 2 * SCK_HALF, rising=False)
    for w in words:
        for b in range(15, -1, -1):
            bit = w >> b & 1
            set_uio(dut, 0, 0, bit)
            await ClockCycles(dut.clk, SCK_HALF, rising=False)
            set_uio(dut, 1, 0, bit)
            await ClockCycles(dut.clk, SCK_HALF, rising=False)
    set_uio(dut, 0, 0, 0)
    await ClockCycles(dut.clk, 2 * SCK_HALF, rising=False)
    set_uio(dut, 0, 1, 0)


async def record_pins(dut, cycles, skip_edges):
    """Log (cycle, pin, value) on each uo_out change. Call right after the core's
    reset is set to release; cycle 0 starts after edge E0 = edge number skip_edges + 1."""
    got, prev, edges = [], 0, 0
    while True:
        await RisingEdge(dut.clk)
        edges += 1
        await FallingEdge(dut.clk)
        cyc = edges - skip_edges - 2
        if cyc >= cycles:
            return got
        assert dut.uo_out.value.is_resolvable, f"X/Z on uo_out at cycle {cyc}"
        cur = dut.uo_out.value.to_unsigned()
        if cyc < 0:
            assert cur == 0, f"pins not 0 while core in reset (edge {edges})"
        for p in range(8):
            if (cur ^ prev) >> p & 1:
                got.append((cyc, p, cur >> p & 1))
        prev = cur
        assert dut.uio_out.value.to_unsigned() & 1 == 0, "core halted unexpectedly"


def check(got, want, label):
    for i, (g, w) in enumerate(zip(got, want)):
        assert g == w, f"{label}: event {i}: got {g}, expected {w}"
    assert len(got) == len(want), f"{label}: got {len(got)} events, expected {len(want)}"
    assert tracecore.decode_uart(got, 0, P) == 0x55, f"{label}: UART byte wrong"


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    set_uio(dut, 0, 1, 0)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)


def golden(prog):
    _, ev = tracecore.run(prog, CYCLES + 10_000, timeout_ok=True)
    return [e for e in ev if e[0] < CYCLES]


@cocotb.test()
async def test_spi_load_then_run(dut):
    prog = tracecore.assemble(PROGRAM.read_text())
    await setup(dut)
    await spi_load(dut, prog)
    got = await record_pins(dut, CYCLES, SYNC_LATENCY)
    check(got, golden(prog), "after SPI load")
    dut._log.info(f"PASS: {len(prog)} words loaded over SPI, {len(got)} pin events match the ISS")


@cocotb.test()
async def test_reset_restarts_without_reload(dut):
    prog = tracecore.assemble(PROGRAM.read_text())
    await setup(dut)
    await spi_load(dut, prog)
    await ClockCycles(dut.clk, 3000, rising=False)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5, rising=False)
    dut.rst_n.value = 1
    got = await record_pins(dut, CYCLES, 0)   # rst_n releases the core directly
    check(got, golden(prog), "after rst_n pulse")
    dut._log.info("PASS: rst_n restarted the loaded program without reloading")


async def drive_uart_frame(dut, byte, period, pin=0):
    """Drive one 8N1 frame on ui_in[pin], P clk cycles per bit, LSB first."""
    bits = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    for b in bits:
        cur = dut.ui_in.value.to_unsigned()
        dut.ui_in.value = (cur & ~(1 << pin)) | (b << pin)
        await ClockCycles(dut.clk, period, rising=False)


@cocotb.test()
async def test_uart_receive(dut):
    """Load a UART RX program, send it a byte on ui[0], expect the byte on uo_out."""
    prog = tracecore.assemble(tracecore.uart_rx_src(P))
    await setup(dut)
    dut.ui_in.value = 1                     # line idle high
    await spi_load(dut, prog)
    await ClockCycles(dut.clk, 50, rising=False)
    for byte in (0x5C, 0xA3):
        if byte != 0x5C:                    # restart the program for the next byte
            dut.rst_n.value = 0
            await ClockCycles(dut.clk, 3, rising=False)
            dut.rst_n.value = 1
            await ClockCycles(dut.clk, 50, rising=False)
        assert dut.uio_out.value.to_unsigned() & 1 == 0, "halted before receiving"
        await drive_uart_frame(dut, byte, P)
        await ClockCycles(dut.clk, 50, rising=False)
        assert dut.uio_out.value.to_unsigned() & 1 == 1, "program did not halt after the frame"
        got = dut.uo_out.value.to_unsigned()
        assert got == byte, f"received {got:#04x}, sent {byte:#04x}"
        dut._log.info(f"PASS: received {byte:#04x} over UART on ui[0]")
