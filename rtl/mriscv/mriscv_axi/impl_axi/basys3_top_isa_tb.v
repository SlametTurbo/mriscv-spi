// basys3_top_isa_tb.v - satu test riscv-tests di SoC penuh (dipanggil tools/run_isa_tests.py)
// +hex=<file> +words=<n> : image program, dimuat langsung ke SRAM
// cetak satu baris "ISA_RESULT ..." lalu selesai

`timescale 1ns/1ps

module tb;

  localparam [13:0] TOHOST_W   = 14'h3FFC;
  localparam [63:0] TIMEOUT_NS = 64'd20_000_000;

  reg clk100 = 1'b0;
  always #5 clk100 = ~clk100;

  reg         spi_ceb  = 1'b1;
  reg         spi_sclk = 1'b0;
  reg         spi_mosi = 1'b0;
  wire  [7:0] led;
  wire  [6:0] seg;
  wire  [3:0] an;
  wire        dp, spi_miso, uart_txd, led_trap, oled_scl, oled_sda;

  pullup (oled_scl);
  pullup (oled_sda);

  basys3_top dut(
    .clk100   (clk100),
    .btnC     (1'b0),
    .sw       (8'd0),
    .led      (led),
    .seg      (seg),
    .dp       (dp),
    .an       (an),
    .spi_sclk (spi_sclk),
    .spi_ceb  (spi_ceb),
    .spi_mosi (spi_mosi),
    .spi_miso (spi_miso),
    .uart_txd (uart_txd),
    .uart_rxd (1'b1),
    .enc_clk  (1'b1),
    .enc_dt   (1'b1),
    .oled_scl (oled_scl),
    .oled_sda (oled_sda),
    .led_trap (led_trap)
  );

  task spi_frame(input [1:0] instr, input [31:0] addr, input [31:0] data);
    reg [65:0] f;
    integer k;
    begin
      f = {instr, addr, data};
      spi_ceb = 1'b0;
      repeat (16) @(posedge clk100);
      for (k = 65; k >= 0; k = k - 1) begin
        spi_mosi = f[k];
        repeat (8) @(posedge clk100);
        spi_sclk = 1'b1;
        repeat (8) @(posedge clk100);
        spi_sclk = 1'b0;
      end
      repeat (8) @(posedge clk100);
      spi_ceb = 1'b1;
      repeat (32) @(posedge clk100);
    end
  endtask

  reg   [8*256-1:0] hex;
  integer           words;
  reg               run = 1'b0;
  reg   [31:0]      cyc = 32'd0;
  reg   [31:0]      tohost;
  reg   [63:0]      t0;

  always @(posedge dut.clk) begin
    if (run) cyc <= cyc + 1;
  end

  initial begin
    if (!$value$plusargs("hex=%s", hex) || !$value$plusargs("words=%d", words)) begin
      $display("ISA_RESULT ERROR butuh +hex=<file> +words=<n>");
      $finish;
    end

    #1 $readmemh(hex, dut.u_impl.SP32B1024_INT.mem, 0, words - 1);

    wait (dut.rst_n);
    repeat (16) @(posedge clk100);
    spi_frame(2'b00, 32'd0, 32'd1);
    run = 1'b1;
    t0  = $time;

    tohost = 32'd0;
    while (tohost == 32'd0 && !led_trap && ($time - t0) < TIMEOUT_NS) begin
      @(posedge clk100);
      tohost = dut.u_impl.SP32B1024_INT.mem[TOHOST_W];
    end

    if (tohost == 32'd1)
      $display("ISA_RESULT PASS cycles=%0d", cyc);
    else if (tohost != 32'd0 && tohost[0])
      $display("ISA_RESULT FAIL test=%0d cycles=%0d", tohost >> 1, cyc);
    else if (tohost != 32'd0)
      $display("ISA_RESULT FAIL test=? tohost=%h cycles=%0d", tohost, cyc);
    else if (led_trap)
      $display("ISA_RESULT TRAP pc=%h cycles=%0d", dut.u_impl.mriscvcore_inst.pc, cyc);
    else
      $display("ISA_RESULT TIMEOUT pc=%h cycles=%0d", dut.u_impl.mriscvcore_inst.pc, cyc);
    $finish;
  end

endmodule
