/**
 * TraceCore v0.3 core: 2-stage F | DX pipeline with cycle-exact timing.
 * Implements docs/spec.md. Instruction memory is external (synchronous read).
 * Opcodes are localparams (no package) so the Tiny Tapeout Yosys flow accepts it.
 */
module tracecore #(
    parameter  int DEPTH    = 256,
    parameter  int NUM_PINS = 8,
    localparam int AW       = $clog2(DEPTH)
) (
    input  logic                clk,
    input  logic                rst_n,

    output logic                imem_en,
    output logic [AW-1:0]       imem_addr,
    input  logic [15:0]         imem_rdata,

    input  logic [11:0]         pins_in,
    output logic [NUM_PINS-1:0] pins_out,
    output logic [3:0]          od_release,
    output logic                halted
);

    localparam logic [3:0] OP_NOP   = 4'h0, OP_SETI  = 4'h1, OP_ADDI  = 4'h2,
                           OP_SHIFT = 4'h3, OP_OUT   = 4'h4, OP_WAIT  = 4'h5,
                           OP_BNZ   = 4'h6, OP_JMP   = 4'h7, OP_WAITX = 4'h8,
                           OP_IN    = 4'h9, OP_WAITL = 4'hA, OP_BZ    = 4'hB,
                           OP_HALT  = 4'hF;

    logic [AW-1:0]       pc;
    logic                ir_valid;
    logic [7:0]          regs [0:7];
    logic [NUM_PINS-1:0] pins;
    logic [3:0]          od_rel;
    logic [15:0]         wait_cnt;

    logic [15:0] ir;
    logic [3:0]  op;
    logic [2:0]  rd, rs, bitsel;
    logic [1:0]  mode;
    logic        bank, lvl;
    logic [7:0]  imm8;
    logic [11:0] imm12;

    assign ir     = imem_rdata;
    assign op     = ir[15:12];
    assign rd     = ir[11:9];
    assign rs     = ir[8:6];
    assign lvl    = ir[8];
    assign bank   = ir[5];
    assign bitsel = ir[4:2];
    assign mode   = ir[1:0];
    assign imm8   = ir[7:0];
    assign imm12  = ir[11:0];

    logic [7:0]    ui_s;
    logic [3:0]    od_pad;
    logic          in_bit, wl_bit, out_bit;
    logic [7:0]    in_val;
    logic          exec, is_wait, is_halt, wait_stall, waitl_stall, taken, stall;
    logic [15:0]   wait_n;
    logic [AW-1:0] pc_dx, target;
    logic [15:0]   off16;

    /**
     * Pin reads. An od pad reads low if this chip drives it low (immediately) or
     * the synchronized pad is low (spec §11).
     */
    always_comb begin
        ui_s    = pins_in[7:0];
        od_pad  = od_rel & pins_in[11:8];
        in_bit  = bank ? od_pad[rs[1:0]] : ui_s[rs];
        wl_bit  = bank ? od_pad[rd[1:0]] : ui_s[rd];
        out_bit = regs[rs][bitsel];

        case (mode)
            2'd0:    in_val = {7'b0, in_bit};
            2'd1:    in_val = {regs[rd][6:0], in_bit};
            2'd2:    in_val = {in_bit, regs[rd][7:1]};
            default: in_val = bank ? {4'b0, od_pad} : ui_s;
        endcase
    end

    /**
     * Control: decides stall (hold pc/ir), flush (taken branch), and next pc.
     * Illegal opcodes are treated as HALT.
     */
    always_comb begin
        exec    = ir_valid && !halted;
        is_wait = exec && (op == OP_WAIT || op == OP_WAITX);
        wait_n  = (op == OP_WAITX) ? {imm12, 4'b0} : {4'b0, imm12};

        wait_stall  = is_wait && ((wait_cnt == 0 && wait_n > 1) || wait_cnt > 1);
        waitl_stall = exec && op == OP_WAITL && wl_bit != lvl;

        case (op)
            OP_NOP, OP_SETI, OP_ADDI, OP_SHIFT, OP_OUT, OP_WAIT, OP_BNZ,
            OP_JMP, OP_WAITX, OP_IN, OP_WAITL, OP_BZ: is_halt = 1'b0;
            OP_HALT:                                  is_halt = exec;
            default:                                  is_halt = exec;
        endcase

        taken  = exec && ((op == OP_BNZ && regs[rd] != 0) ||
                          (op == OP_BZ  && regs[rd] == 0) ||
                           op == OP_JMP);
        pc_dx  = pc - 1'b1;
        off16  = {{8{imm8[7]}}, imm8};
        target = (op == OP_JMP) ? imm12[AW-1:0] : pc_dx + off16[AW-1:0];

        stall  = halted || is_halt || wait_stall || waitl_stall;
    end

    assign imem_en    = !stall;
    assign imem_addr  = pc;
    assign pins_out   = pins;
    assign od_release = od_rel;

    wire _unused = &{1'b0, off16};

    /**
     * State update. Synchronous active-low reset; every flop reset (spec §6).
     */
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pc       <= '0;
            ir_valid <= 1'b0;
            pins     <= '0;
            od_rel   <= 4'b1111;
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
                    OP_SETI:  regs[rd] <= imm8;
                    OP_ADDI:  regs[rd] <= regs[rd] + imm8;
                    OP_SHIFT: regs[rd] <= ir[0] ? {regs[rd][6:0], 1'b0} : {1'b0, regs[rd][7:1]};
                    OP_IN:    regs[rd] <= in_val;
                    OP_OUT: begin
                        if (bank) od_rel[rd[1:0]] <= out_bit;
                        else      pins[rd]        <= out_bit;
                    end
                    default: ;
                endcase
            end
        end
    end

endmodule
