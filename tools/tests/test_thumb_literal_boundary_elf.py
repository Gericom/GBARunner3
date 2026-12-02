#!/usr/bin/env python3
"""Check guest Thumb PC-relative reads at the end of the relocated ROM window."""
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_SPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R11,
)

from test_hicode_dispatch_elf import load_elf


def verify(symbols, sections, pc, rd, imm):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, length in ((0, 0x8000), (0x02000000, 0x800000),
                         (0x06800000, 0x100000), (0xffffc000, 0x4000)):
        cpu.mem_map(base, length)
    for addr, data in sections:
        cpu.mem_write(addr, data)

    def word(address, value):
        cpu.mem_write(address, struct.pack('<I', value))

    registers = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                 UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7)
    instruction = 0x4800 | (rd << 8) | imm
    literal = ((pc + 4) & ~3) + imm * 4
    guest_literal = literal - 0x02200000 + 0x08000000
    expected = 0x030014b4 ^ rd
    block = 0x02180000
    word(symbols['sdc_romBlockToCacheBlock'] + ((guest_literal - 0x08000000) >> 12) * 4, block)
    word(block + (guest_literal & 4095), expected)
    word(literal, 0xdeadbeef)  # DS mirror data at the unconverted address
    word(symbols['memu_inst_addr'], 0x08001234)  # unrelated earlier fault
    cpu.mem_write(pc, struct.pack('<H', instruction))
    cpu.reg_write(UC_ARM_REG_CPSR, 0xd7)
    cpu.reg_write(UC_ARM_REG_SPSR, 0x30)
    cpu.reg_write(UC_ARM_REG_LR, pc + 8)
    cpu.emu_start(symbols['memu_thumbDispatch'], symbols['thumbDispatchContinue'], count=15)
    assert cpu.reg_read(UC_ARM_REG_R0) == instruction
    assert struct.unpack('<I', cpu.mem_read(symbols['memu_inst_addr'], 4))[0] == pc + 8, 'stale abort address'

    # Enter the selected linked Rd handler; the dispatch table uses hardware
    # DTCM mirrors which are outside this fixture. The region lookup, cache
    # read, register write and abort-mode exception return all run normally.
    cpu.reg_write(UC_ARM_REG_CPSR, 0xd1)
    cpu.reg_write(UC_ARM_REG_R11, instruction | (instruction << 16))
    cpu.emu_start(symbols[f'memu_thumbLdrPcR{rd}'], pc + 2, count=150)
    assert cpu.reg_read(UC_ARM_REG_PC) == pc + 2
    assert cpu.reg_read(registers[rd]) == expected, (hex(pc), rd, hex(literal))


if __name__ == '__main__':
    symbols, sections = load_elf(Path(sys.argv[1]))
    for rd in range(8):
        verify(symbols, sections, 0x023fffb6, rd, 0x3d)
        verify(symbols, sections, 0x023ffffc, rd, 0)
    print('PASS: 16 linked Thumb literal reads across the relocated ROM boundary')
