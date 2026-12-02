#include "AsmMacros.inc"

// The halfword dispatch tables can only represent addresses in ITCM.
.section ".itcm", "ax"
.macro busEntry name
    arm_func memu_\name
        ldr pc, =.L\name
.endm
busEntry load8FlashBus
busEntry load16FlashBus
busEntry load32FlashBus
busEntry store8FlashBus
busEntry store16FlashBus
busEntry store32FlashBus
.ltorg

.section ".ewram.bss", "aw", %nobits
.balign 8
.global flashBusStackBase
flashBusStackBase:
    .space 2048
.global flashBusStackEnd
flashBusStackEnd:

.section ".ewram", "ax"
.arm
.align 2
// Refill/eviction can enter FatFs. The VM's banked scratch stack is too
// small for that call chain. Mask IRQs before borrowing a private stack.
.macro enterBus
    mrs r12, cpsr
    orr r11, r12, #0x80
    msr cpsr_c, r11
    mov r11, sp
    ldr sp, =flashBusStackEnd
    push {r0-r3,r10-r12,lr}
.endm
.macro leaveBus
    mov sp, r11
    msr cpsr_c, r12
    bx lr
.endm

.Lload8FlashBus:
    mov r10, #1
    b .Lread
.Lload16FlashBus:
    mov r10, #2
    b .Lread
.Lload32FlashBus:
    mov r10, #4
.Lread:
    enterBus
    mov r0, r8
    bl flash_busRead8
    and r9, r0, #255
    pop {r0-r3,r10-r12,lr}
    cmp r10, #1
    beq .Lreturn
    orr r9, r9, r9, lsl #8
    cmp r10, #4
    orreq r9, r9, r9, lsl #16
    beq .Lreturn
    tst r8, #1
    movne r9, r9, ror #8
.Lreturn:
    leaveBus

.Lstore32FlashBus:
    and r10, r8, #3
    mov r10, r10, lsl #3
    mov r9, r9, lsr r10
    b .Lstore8FlashBus
.Lstore16FlashBus:
    tst r8, #1
    movne r9, r9, lsr #8
.Lstore8FlashBus:
    enterBus
    and r1, r9, #255
    mov r0, r8
    bl flash_busWrite8
    pop {r0-r3,r10-r12,lr}
    leaveBus
.ltorg
