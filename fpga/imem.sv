`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 11/10/2026 11:36:53 PM
// Design Name: 
// Module Name: imem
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


module imem#(
    parameter string FILE = "uart.hex",
    parameter int DEPTH = 256,
    localparam int AW = $clog2(DEPTH)
    )(
    input logic clk,
    input logic en,
    input logic [AW-1:0] addr,
    output logic [15:0] rdata
    );
    
    logic [15:0] mem [0:DEPTH-1];
    initial begin
        for (int i = 0; i < 256; i++) begin
            mem[i] = 16'h0000;
        end
        $readmemh(FILE, mem);
    end
      
    always_ff@(posedge clk) begin
        if (en) begin
            rdata <= mem[addr];
        end
    end
endmodule
