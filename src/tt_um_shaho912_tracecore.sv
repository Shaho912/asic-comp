/*
 * Copyright (c) 2026 Shaho Solaman
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

/**
 * Tiny Tapeout top: TraceCore + SPI program loader + 128-word instruction RAM.
 * uo[7:0] = core pins, uio[0] = halted (out), uio[1] = SCK, uio[2] = CS_N,
 * uio[3] = MOSI (in). The core is held in reset while CS_N is low (spec §10).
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

    localparam int DEPTH = 128;
    localparam int AW    = $clog2(DEPTH);

    logic          imem_en;
    logic [AW-1:0] imem_addr;
    logic [15:0]   imem_rdata;
    logic          halted;

    logic          we, cs_n_sync;
    logic [AW-1:0] waddr;
    logic [15:0]   wdata;

    spi_loader #(.DEPTH(DEPTH)) u_loader (
        .clk       (clk),
        .rst_n     (rst_n),
        .sck       (uio_in[1]),
        .cs_n      (uio_in[2]),
        .mosi      (uio_in[3]),
        .we        (we),
        .waddr     (waddr),
        .wdata     (wdata),
        .cs_n_sync (cs_n_sync)
    );

    imem_ram #(.DEPTH(DEPTH)) u_imem (
        .clk   (clk),
        .en    (imem_en),
        .addr  (imem_addr),
        .rdata (imem_rdata),
        .we    (we),
        .waddr (waddr),
        .wdata (wdata)
    );

    wire core_rst_n = rst_n & cs_n_sync;

    tracecore #(.DEPTH(DEPTH), .NUM_PINS(8)) u_core (
        .clk        (clk),
        .rst_n      (core_rst_n),
        .imem_en    (imem_en),
        .imem_addr  (imem_addr),
        .imem_rdata (imem_rdata),
        .pins_out   (uo_out),
        .halted     (halted)
    );

    assign uio_out = {7'b0, halted};
    assign uio_oe  = 8'b0000_0001;

    wire _unused = &{ena, ui_in, uio_in[7:4], uio_in[0], 1'b0};

endmodule

`default_nettype wire
