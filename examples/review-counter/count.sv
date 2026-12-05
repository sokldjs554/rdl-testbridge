// Deliberate head defect: the new range is 2..9 but code 7 is rejected.
module sample_count(input [3:0] value, output base_ok, head_ok);
  assign base_ok = value >= 2 && value <= 5;
  assign head_ok = value >= 2 && value <= 9 && value != 7;
endmodule

module probe;
  reg [3:0] value;
  wire base_ok, head_ok;
  sample_count dut(value, base_ok, head_ok);
  initial begin
    $display("value,base,head");
    for (integer i = 0; i < 16; i++) begin
      value = i; #1; $display("%0d,%b,%b", value, base_ok, head_ok);
    end
  end
endmodule
