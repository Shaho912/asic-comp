/**
 * Instruction memory, flip-flop based (spec §10).
 * Read port matches imem.sv; write port is driven by the SPI loader.
 * Contents have no reset: they survive rst_n and are random at power-up.
 */
module imem_ram #(
    parameter  int DEPTH = 128,
    localparam int AW    = $clog2(DEPTH)
) (
    input  logic          clk,

    input  logic          en,
    input  logic [AW-1:0] addr,
    output logic [15:0]   rdata,

    input  logic          we,
    input  logic [AW-1:0] waddr,
    input  logic [15:0]   wdata
);

    logic [15:0] mem [0:DEPTH-1];

    always_ff @(posedge clk) begin
        if (we) mem[waddr] <= wdata;
        if (en) rdata      <= mem[addr];
    end

endmodule
