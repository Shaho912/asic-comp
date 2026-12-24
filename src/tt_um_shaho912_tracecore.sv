/*
 * Copyright (c) 2026 Shaho Solaman
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

/**
 * Tiny Tapeout top: TraceCore + program ROM.
 * uo_out[7:0] = core output pins, uio[0] = halted (output). Other pins unused.
 */
module tt_um_shaho912_tracecore (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

    localparam int DEPTH = 32;
    localparam int AW    = $clog2(DEPTH);

    logic          imem_en;
    logic [AW-1:0] imem_addr;
    logic [15:0]   imem_rdata;
    logic          halted;

    imem_rom #(.DEPTH(DEPTH)) u_imem (
        .clk   (clk),
        .en    (imem_en),
        .addr  (imem_addr),
        .rdata (imem_rdata)
    );

    tracecore #(.DEPTH(DEPTH), .NUM_PINS(8)) u_core (
        .clk        (clk),
        .rst_n      (rst_n),
        .imem_en    (imem_en),
        .imem_addr  (imem_addr),
        .imem_rdata (imem_rdata),
        .pins_out   (uo_out),
        .halted     (halted)
    );

    assign uio_out = {7'b0, halted};
    assign uio_oe  = 8'b0000_0001;

    wire _unused = &{ena, ui_in, uio_in, 1'b0};

endmodule

`default_nettype wire
