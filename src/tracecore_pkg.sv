`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 11/15/2026 09:42:58 PM
// Design Name: 
// Module Name: tracecore_pkg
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


package tracecore_pkg;
    typedef enum logic [3:0] {
        OP_NOP   = 4'h0,
        OP_SETI  = 4'h1,
        OP_ADDI  = 4'h2,
        OP_SHR   = 4'h3,
        OP_OUT   = 4'h4,
        OP_WAIT  = 4'h5,
        OP_BNZ   = 4'h6,
        OP_JMP   = 4'h7,
        OP_WAITX = 4'h8,
        OP_HALT  = 4'hF
    } opcode_t;
endpackage
