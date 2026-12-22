# Start-up code for a C program on the Cache-22 platform: set the global and
# stack pointers, clear .bss, call main, and store its result to the halt
# address. Any trap ends the run with exit code 99.

    .section .text.init
    .globl _start
_start:
    .option push
    .option norelax             # gp is not usable before this line
    la   gp, __global_pointer$
    .option pop
    la   sp, _stack
    la   t0, trap
    csrw mtvec, t0
    la   t0, __bss_start
    la   t1, _end
1:  bgeu t0, t1, 2f
    sd   zero, 0(t0)
    addi t0, t0, 8
    j    1b
2:  li   a0, 0
    li   a1, 0
    call main
    j    halt

    .balign 4
trap:
    li   a0, 99
halt:
    li   t0, 0x10000008
    sd   a0, 0(t0)
3:  j    3b
