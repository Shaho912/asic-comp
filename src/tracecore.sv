`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 11/10/2026 11:36:10 PM
// Design Name: 
// Module Name: tracecore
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

/**
 * TraceCore v0.1 core: 2-stage F | DX pipeline with cycle-exact timing.
 * Implements docs/spec.md. Instruction memory is external (synchronous read).
 */
module tracecore
    import tracecore_pkg::*;
#(
    parameter  int DEPTH    = 256,
    parameter  int NUM_PINS = 8,
    localparam int AW       = $clog2(DEPTH)
) (
    input  logic                clk,
    input  logic                rst_n,

    output logic                imem_en,
    output logic [AW-1:0]       imem_addr,
    input  logic [15:0]         imem_rdata,

    output logic [NUM_PINS-1:0] pins_out,
    output logic                halted
);

    logic [AW-1:0]       pc;
    logic                ir_valid;
    logic [7:0]          regs [0:7];
    logic [NUM_PINS-1:0] pins;
    logic [15:0]         wait_cnt;

    logic [15:0] ir;
    opcode_t     op;
    logic [2:0]  rd, rs;
    logic [7:0]  imm8;
    logic [11:0] imm12;

    assign ir    = imem_rdata;
    assign op    = opcode_t'(ir[15:12]);
    assign rd    = ir[11:9];
    assign rs    = ir[8:6];
    assign imm8  = ir[7:0];
    assign imm12 = ir[11:0];

    logic          exec, is_wait, is_halt, wait_stall, taken, stall;
    logic [15:0]   wait_n;
    logic [AW-1:0] pc_dx, target;

    /**
     * Control: decides stall (hold pc/ir), flush (taken branch), and next pc.
     * Illegal opcodes are treated as HALT.
     */
    always_comb begin
        exec    = ir_valid && !halted;
        is_wait = exec && (op == OP_WAIT || op == OP_WAITX);
        wait_n  = (op == OP_WAITX) ? {imm12, 4'b0} : {4'b0, imm12};

        wait_stall = is_wait && ((wait_cnt == 0 && wait_n > 1) || wait_cnt > 1);

        unique case (op)
            OP_NOP, OP_SETI, OP_ADDI, OP_SHR, OP_OUT,
            OP_WAIT, OP_BNZ, OP_JMP, OP_WAITX: is_halt = 1'b0;
            default:                           is_halt = exec;
        endcase

        taken  = exec && ((op == OP_BNZ && regs[rd] != 0) || op == OP_JMP);
        pc_dx  = pc - 1'b1;
        target = (op == OP_JMP) ? imm12[AW-1:0] : pc_dx + AW'($signed(imm8));

        stall  = halted || is_halt || wait_stall;
    end

    assign imem_en   = !stall;
    assign imem_addr = pc;
    assign pins_out  = pins;

    /**
     * State update. Synchronous active-low reset; every flop reset (spec §6).
     */
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pc       <= '0;
            ir_valid <= 1'b0;
            pins     <= '0;
            wait_cnt <= '0;
            halted   <= 1'b0;
            for (int i = 0; i < 8; i++) regs[i] <= '0;
        end else begin
            if (!stall) begin
                pc       <= taken ? target : pc + 1'b1;
                ir_valid <= !taken;
            end

            if (is_halt) halted <= 1'b1;

            if (is_wait) begin
                if (wait_cnt == 0) begin
                    if (wait_n > 1) wait_cnt <= wait_n - 1'b1;
                end else begin
                    wait_cnt <= wait_cnt - 1'b1;
                end
            end

            if (exec) begin
                case (op)
                    OP_SETI: regs[rd]  <= imm8;
                    OP_ADDI: regs[rd]  <= regs[rd] + imm8;
                    OP_SHR:  regs[rd]  <= regs[rd] >> 1;
                    OP_OUT:  pins[rd]  <= regs[rs][0];
                    default: ;
                endcase
            end
        end
    end

endmodule
