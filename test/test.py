# SPDX-License-Identifier: Apache-2.0
"""Golden-model test: run firmware/uart_loop.s on the chip and compare every
uo_out change, cycle for cycle, against the ISS (tools/tracecore.py).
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


@cocotb.test()
async def test_uart_loop_matches_iss(dut):
    prog = tracecore.assemble(PROGRAM.read_text())
    _, iss_ev = tracecore.run(prog, CYCLES + 10_000, timeout_ok=True)
    want = [e for e in iss_ev if e[0] < CYCLES]

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1

    got, prev, edges = [], 0, 0
    while True:
        await RisingEdge(dut.clk)
        edges += 1
        await FallingEdge(dut.clk)
        cyc = edges - 2
        if cyc >= CYCLES:
            break
        assert dut.uo_out.value.is_resolvable, f"X/Z on uo_out at cycle {cyc}"
        cur = dut.uo_out.value.to_unsigned()
        for p in range(8):
            if (cur ^ prev) >> p & 1:
                got.append((cyc, p, cur >> p & 1))
        prev = cur
        assert dut.uio_out.value.to_unsigned() & 1 == 0, "core halted unexpectedly"

    for i, (g, w) in enumerate(zip(got, want)):
        assert g == w, f"event {i}: got {g}, expected {w}"
    assert len(got) == len(want), f"got {len(got)} events, expected {len(want)}"

    byte = tracecore.decode_uart(got, 0, P)
    assert byte == 0x55, f"decoded {byte:#x}"
    dut._log.info(f"PASS: {len(got)} pin events match the ISS, UART byte {byte:#04x}")
