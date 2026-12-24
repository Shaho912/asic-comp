/**
 * SPI program loader (spec §10). Mode 0, MSB first, 16-bit words written to
 * imem addresses 0, 1, 2, ... for each CS_N-low transfer. Everything runs on
 * clk: SPI pins are synchronized and SCK edges become one-cycle enables.
 * SCK must be at most clk/8.
 */
module spi_loader #(
    parameter  int DEPTH = 128,
    localparam int AW    = $clog2(DEPTH)
) (
    input  logic          clk,
    input  logic          rst_n,
    input  logic          sck,
    input  logic          cs_n,
    input  logic          mosi,
    output logic          we,
    output logic [AW-1:0] waddr,
    output logic [15:0]   wdata,
    output logic          cs_n_sync
);

    localparam logic [AW:0] LAST = DEPTH[AW:0] - 1'b1;

    logic          sck_sync, mosi_sync;
    logic          sck_prev, cs_prev;
    logic          sck_rise, cs_fall;
    logic [3:0]    count;
    logic [14:0]   shift;
    logic [AW:0]   addr;

    sync_ff2 #(.RESET_VAL(1'b0)) u_sync_sck  (.clk(clk), .rst_n(rst_n), .async_in(sck),  .sync_out(sck_sync));
    sync_ff2 #(.RESET_VAL(1'b0)) u_sync_mosi (.clk(clk), .rst_n(rst_n), .async_in(mosi), .sync_out(mosi_sync));
    sync_ff2 #(.RESET_VAL(1'b1)) u_sync_cs   (.clk(clk), .rst_n(rst_n), .async_in(cs_n), .sync_out(cs_n_sync));

    assign sck_rise = sck_sync && !sck_prev;
    assign cs_fall  = !cs_n_sync && cs_prev;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            sck_prev <= 1'b0;
            cs_prev  <= 1'b1;
            count    <= '0;
            shift    <= '0;
            addr     <= '0;
            we       <= 1'b0;
            waddr    <= '0;
            wdata    <= '0;
        end else begin
            sck_prev <= sck_sync;
            cs_prev  <= cs_n_sync;
            we       <= 1'b0;

            if (cs_fall) begin
                count <= '0;
                addr  <= '0;
            end else if (!cs_n_sync && sck_rise) begin
                shift <= {shift[13:0], mosi_sync};
                count <= count + 1'b1;
                if (count == 4'd15 && addr <= LAST) begin
                    we    <= 1'b1;
                    wdata <= {shift, mosi_sync};
                    waddr <= addr[AW-1:0];
                    addr  <= addr + 1'b1;
                end
            end
        end
    end

endmodule
