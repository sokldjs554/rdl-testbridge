`timescale 1ns/1ps
module tb_fifo;
    reg clk = 0, rst = 0, push = 0, pop = 0;
    reg [7:0] din = 0;
    wire [7:0] dout;
    wire full, empty;
    wire [2:0] count;
    sync_fifo dut(.*);
    always #5 clk = ~clk;

    // The oracle shifts a queue on reads. It does not share the DUT's pointers.
    reg [7:0] queue [0:3];
    reg [7:0] last_read = 0;
    integer used = 0, checks = 0, errors = 0;
    string suite;
    task automatic step(input bit reset_i, input bit push_i, input bit pop_i,
                        input reg [7:0] value_i);
        integer i;
        begin
            @(negedge clk);
            rst = reset_i;
            push = push_i;
            pop = pop_i;
            din = value_i;
            if (rst) begin
                used = 0;
                last_read = 0;
            end else begin
                if (pop && used > 0) begin
                    last_read = queue[0];
                    for (i = 1; i < used; i = i + 1)
                        queue[i-1] = queue[i];
                    used = used - 1;
                end
                if (push && used < 4) begin
                    queue[used] = din;
                    used = used + 1;
                end
            end
            @(posedge clk);
            #1;
            checks = checks + 1;
            if (count !== used[2:0] || empty !== (used == 0) ||
                full !== (used == 4) || dout !== last_read) begin
                errors = errors + 1;
                $display("MISMATCH step=%0d rst=%0b push=%0b pop=%0b expected_count=%0d actual_count=%0d expected_full=%0b actual_full=%0b expected_empty=%0b actual_empty=%0b expected_dout=%02h actual_dout=%02h", checks, rst, push, pop, used, count, (used == 4), full, (used == 0), empty, last_read, dout);
            end
        end
    endtask
    initial begin
        if (!$value$plusargs("suite=%s", suite))
            $fatal(1, "suite argument is required");
        step(1,0,0,0);
        if (suite == "boundary") begin
            step(0,0,1,0);       // empty read
            step(0,1,1,8'h11);   // empty simultaneous push/pop accepts only push
            step(0,1,0,8'h22);
            step(0,1,0,8'h33);
            step(0,1,0,8'h44);
            step(0,1,0,8'hff);   // full push rejected
            step(0,1,1,8'h55);   // full simultaneous pop/push preserves occupancy
            repeat (5) step(0,0,1,0);
        end else if (suite == "ordering") begin
            step(0,1,0,8'hde);
            step(0,1,0,8'had);
            step(0,1,1,8'hbe);
            step(0,0,0,0);
            step(0,1,1,8'hef);
            step(0,1,1,8'h17);   // wraps write pointer
            repeat (3) step(0,0,1,0);
        end else if (suite == "reset") begin
            step(0,1,0,8'h12);
            step(0,1,1,8'h34);
            step(1,1,1,8'h56);   // reset wins over requests and clears dout
            step(0,0,1,0);
            step(0,1,0,8'h78);
            step(0,0,1,0);
        end else begin
            $fatal(1, "unknown suite");
        end
        $display("RESULT suite=%0s checks=%0d errors=%0d", suite, checks, errors);
        $finish;
    end
endmodule
