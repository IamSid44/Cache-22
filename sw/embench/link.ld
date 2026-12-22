/* 64 KiB of RAM at address 0: code, constants, data, then the stack growing
   down from the top. */
ENTRY(_start)
SECTIONS
{
  . = 0;
  .text   : { *(.text.init) *(.text .text.*) }
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) }
  . = ALIGN(16);
  .data   : { __global_pointer$ = . + 0x800; *(.data .data.* .sdata .sdata.*) }
  . = ALIGN(16);
  __bss_start = .;
  .bss (NOLOAD) : { *(.sbss .sbss.* .bss .bss.* COMMON) }
  . = ALIGN(16);
  _end = .;
  _stack = 0x10000;
  /DISCARD/ : { *(.comment .note* .eh_frame* .riscv.attributes) }
}
