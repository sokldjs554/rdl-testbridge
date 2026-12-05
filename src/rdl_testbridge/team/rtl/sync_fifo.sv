`timescale 1ns/1ps
// Four-entry FIFO. At full occupancy a simultaneous pop frees a slot for a push.
// Empty reads leave dout unchanged, including during an empty simultaneous push.
module sync_fifo (
    input wire clk, input wire rst,
    input wire push, input wire pop, input wire [7:0] din,
    output reg [7:0] dout, output wire empty, output wire full,
    output reg [2:0] count
);
    reg [7:0] mem [0:3];
    reg [1:0] rd_ptr, wr_ptr;
    assign empty = count == 0;
    assign full = count == 4;
    wire take_pop = pop && !empty;
`ifdef FAULT_FULL_SWAP
    wire take_push = push && !full;
`else
    wire take_push = push && (!full || take_pop);
`endif

    always @(posedge clk) begin
        if (rst) begin
            count <= 0;
            rd_ptr <= 0;
            wr_ptr <= 0;
            dout <= 0;
        end else begin
            if (take_pop) begin
                dout <= mem[rd_ptr];
                rd_ptr <= rd_ptr + 1'b1;
            end
            if (take_push) begin
                mem[wr_ptr] <= din;
                wr_ptr <= wr_ptr + 1'b1;
            end
            case ({take_push, take_pop})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
endmodule
