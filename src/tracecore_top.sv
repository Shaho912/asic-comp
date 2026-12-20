`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 11/15/2026 09:43:55 PM
// Design Name: 
// Module Name: tracecore_top
// Project Name: 
// Target Devices: 
// Tool Versions: 
// Description: 
// 
// Dependencies: 
// 
// Revision:
// Revision 0.01 - File Created
// Additional Comments:
// 
//////////////////////////////////////////////////////////////////////////////////

module tracecore_top #(
    parameter        FILE     = "uart.hex",
    parameter int    DEPTH    = 256,
    parameter int    NUM_PINS = 8
) (
    input  logic                clk,
    input  logic                rst_n,
    output logic [NUM_PINS-1:0] pins_out,
    output logic                halted
);

    localparam int AW = $clog2(DEPTH);

    logic          imem_en;
    logic [AW-1:0] imem_addr;
    logic [15:0]   imem_rdata;

    imem #(.FILE(FILE), .DEPTH(DEPTH)) u_imem (
        .clk   (clk),
        .en    (imem_en),
        .addr  (imem_addr),
        .rdata (imem_rdata)
    );

    tracecore #(.DEPTH(DEPTH), .NUM_PINS(NUM_PINS)) u_core (
        .clk        (clk),
        .rst_n      (rst_n),
        .imem_en    (imem_en),
        .imem_addr  (imem_addr),
        .imem_rdata (imem_rdata),
        .pins_out   (pins_out),
        .halted     (halted)
    );

endmodule
