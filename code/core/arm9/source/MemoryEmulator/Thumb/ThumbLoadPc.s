.section ".itcm", "ax"
.altmacro

#include "AsmMacros.inc"
#include "ThumbMacros.inc"
#include "VirtualMachine/VMDtcmDefs.inc"
#include "SdCache/SdCacheDefs.h"

#ifdef GBAR3_HICODE_CACHE_MAPPING

.macro memu_thumbLdrPcRd rd
    .balign 8
    arm_func memu_thumbLdrPcR\rd
        mov r10, #0
        ldr r10, [r10, #memu_inst_addr]
        and r8, r11, #0xFF
        sub r8, r8, #1
        bic r10, r10, #3
        add r8, r10, r8, lsl #2

        // Route the effective address through the same region table as LDR.
        bl memu_load32

        mov r\rd, r9
        memu_thumbReturn
.endm

generate memu_thumbLdrPcRd, 8

#endif
