// riscv_test.h - env riscv-tests untuk SoC mriscv (pengganti env/p resmi)
//
// Env resmi memakai CSR (mtvec, mhartid, ...) dan ecall, yang tidak ada di
// core ini. Di sini hasil ditulis ke word "tohost" di SRAM lalu CPU berputar
// di tempat; testbench yang membaca word itu. Konvensi nilainya sama dengan
// riscv-tests: 1 = lulus, (TESTNUM << 1) | 1 = gagal di test ke-TESTNUM.

#ifndef _ENV_MRISCV_TEST_H
#define _ENV_MRISCV_TEST_H

// word terakhir-ke-4 SRAM 64 KB, di luar .text/.data test mana pun
#define TOHOST_ADDR 0xFFF0

#define TESTNUM gp

#define RVTEST_RV32U
#define RVTEST_RV64U

#define INIT_XREG \
  li x1, 0;  li x2, 0;  li x3, 0;  li x4, 0;  li x5, 0;  li x6, 0;  \
  li x7, 0;  li x8, 0;  li x9, 0;  li x10, 0; li x11, 0; li x12, 0; \
  li x13, 0; li x14, 0; li x15, 0; li x16, 0; li x17, 0; li x18, 0; \
  li x19, 0; li x20, 0; li x21, 0; li x22, 0; li x23, 0; li x24, 0; \
  li x25, 0; li x26, 0; li x27, 0; li x28, 0; li x29, 0; li x30, 0; \
  li x31, 0;

#define RVTEST_CODE_BEGIN \
  .section .text.init;    \
  .globl _start;          \
_start:                   \
  INIT_XREG;

#define RVTEST_CODE_END

// tanpa fence: core ini men-trap fence, dan PASS tidak boleh ikut gagal karenanya
#define RVTEST_PASS          \
  li TESTNUM, 1;             \
  li t0, TOHOST_ADDR;        \
  sw TESTNUM, 0(t0);         \
1: j 1b;

#define RVTEST_FAIL          \
  beqz TESTNUM, 2f;          \
  slli TESTNUM, TESTNUM, 1;  \
  ori TESTNUM, TESTNUM, 1;   \
  j 3f;                      \
2: li TESTNUM, 0xFFE;        \
3: li t0, TOHOST_ADDR;       \
  sw TESTNUM, 0(t0);         \
1: j 1b;

#define RVTEST_DATA_BEGIN    \
  .align 4;                  \
  .globl begin_signature;    \
begin_signature:

#define RVTEST_DATA_END      \
  .align 4;                  \
  .globl end_signature;      \
end_signature:

#endif
