#!/usr/bin/env python3
"""Execute linked production save byte/deferred code and ARM7 acknowledgments.

FatFs call outcomes, nested-IRQ boundaries and CP15 are controlled seams.
This does not emulate SD durability, simultaneous CPUs or power-button timing.
"""
import argparse
import json
import struct
from pathlib import Path
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7
from unicorn.arm_const import UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR
from test_hicode_dispatch_elf import load_elf

parser=argparse.ArgumentParser()
parser.add_argument('arm9',type=Path)
parser.add_argument('--arm7',type=Path)
parser.add_argument('--output',type=Path)
args=parser.parse_args()
symbols,sections=load_elf(args.arm9)
results=[]
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
SAVED=(UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
       UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11)

def offset(path,type_name,member):
    with path.open('rb') as stream:
        dwarf=ELFFile(stream).get_dwarf_info()
        for cu in dwarf.iter_CUs():
            for die in cu.iter_DIEs():
                name=die.attributes.get('DW_AT_name')
                if not name or name.value.decode()!=type_name: continue
                if die.tag=='DW_TAG_typedef': die=die.get_DIE_from_attribute('DW_AT_type')
                for child in die.iter_children():
                    name=child.attributes.get('DW_AT_name')
                    if child.tag=='DW_TAG_member' and name and name.value.decode()==member:
                        return child.attributes['DW_AT_data_member_location'].value
    raise AssertionError((type_name,member,'missing DWARF layout'))

def put(cpu,address,value): cpu.mem_write(address,struct.pack('<I',value))
def passed(name): results.append({'case':name,'result':'PASS'})
def machine(image):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    for base,size in ((0,0x8000),(0x02000000,0x1000000),(0x03000000,0x1000000),
                      (0x04000000,0x10000),(0x06800000,0x100000),(0xFFFF8000,0x8000),(0x07000000,0x1000)):
        cpu.mem_map(base,size)
    for address,data in image: cpu.mem_write(address,data)
    return cpu

def call(cpu,address,*values,expect_fault=False, budget=200000):
    cpu.reg_write(UC_ARM_REG_CPSR,0xD3)
    cpu.reg_write(UC_ARM_REG_SP,0x0300F000)
    cpu.reg_write(UC_ARM_REG_LR,0x07000000)
    for reg,value in zip(REGS,values): cpu.reg_write(reg,value)
    for i,reg in enumerate(SAVED): cpu.reg_write(reg,0xBEEF0000+i)
    cpu.emu_start(address,0x07000000,count=budget)
    if expect_fault:
        assert cpu.reg_read(UC_ARM_REG_PC)==symbols['sav_persistenceFault'] & ~1,'terminal hook not reached'
        assert cpu.mem_read(symbols['gGbaSaveShared'],1)==b'\4','error not published before terminal hook'
        assert cpu.reg_read(UC_ARM_REG_CPSR)&0x80,'terminal transition must mask IRQs'
        return None
    assert cpu.reg_read(UC_ARM_REG_PC)==0x07000000,'instruction budget exhausted'
    assert cpu.reg_read(UC_ARM_REG_SP)==0x0300F000,'stack imbalance'
    assert [cpu.reg_read(r) for r in SAVED]==[0xBEEF0000+i for i in range(len(SAVED))],'callee-saved registers'
    return cpu.reg_read(UC_ARM_REG_R0)

file_size_offset=offset(args.arm9,'FIL','obj')+offset(args.arm9,'FFOBJID','objsize')
shared_size_offset=offset(args.arm9,'gba_save_shared_t','saveDataSize')
assert shared_size_offset==8 and offset(args.arm9,'gba_save_shared_t','saveState')==0

for name in ('sSaveFileOpen', 'sFlashSectorDirty'):
    address=next(value for key,value in symbols.items() if key.endswith(name))
    assert 0x02000000<=address<0x02400000,(name,hex(address),'byte latch must not be VRAM-backed')
    passed(f'main-ram-byte-latch-{name}')

for width in (8,16,32):
    for initial_state in (0,1,2,3,4):
        cpu=machine(sections)
        cpu.mem_write(symbols['gSaveData'],b'\0'*4)
        cpu.mem_write(symbols['gGbaSaveShared'],bytes([initial_state]))
        cpu.reg_write(UC_ARM_REG_CPSR,0xd1)
        cpu.reg_write(UC_ARM_REG_SP,0x0300f000)
        cpu.reg_write(UC_ARM_REG_LR,0x07000000)
        cpu.reg_write(UC_ARM_REG_R8,0x0e000000)
        cpu.reg_write(UC_ARM_REG_R9,0x79)
        def skip_drain(c,pc,size,_):
            if size==4:
                instruction=struct.unpack('<I',c.mem_read(pc,4))[0]
                if instruction&0x0f000010==0x0e000010 and (instruction>>8)&15==15:
                    c.reg_write(UC_ARM_REG_PC,pc+4)
        cpu.hook_add(UC_HOOK_CODE,skip_drain)
        cpu.emu_start(symbols[f'memu_store{width}Sram'],0x07000000,count=1000)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x07000000
        assert bytes(cpu.mem_read(symbols['gSaveData'],width//8))==bytes([0x79])*(width//8)
        assert cpu.mem_read(symbols['gGbaSaveShared'],1)==bytes([4 if initial_state==4 else 1]),(width,initial_state)
        passed(f'guest-sram-store-{width}-state-{initial_state}')

# Run the guest memory handlers through their low-address dispatch entries.
# The chip ID path stays entirely in linked production code.
def bus_access(cpu, operation, width, address, value=0):
    entry = symbols[f'memu_{operation}{width}FlashBus']
    assert 0 < entry < 0x8000 and entry % 4 == 0
    cpsr = 0x51  # FIQ mode with IRQ enabled on entry, like nested memory dispatch.
    cpu.reg_write(UC_ARM_REG_CPSR, cpsr)
    cpu.reg_write(UC_ARM_REG_SP, 0x0300f000)
    cpu.reg_write(UC_ARM_REG_LR, 0x07000000)
    preserved = REGS + SAVED[:4]
    for i, reg in enumerate(preserved):
        cpu.reg_write(reg, 0x12340000 + i)
    cpu.reg_write(UC_ARM_REG_R8, address)
    cpu.reg_write(UC_ARM_REG_R9, value)
    cpu.emu_start(entry, 0x07000000, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == 0x07000000
    assert cpu.reg_read(UC_ARM_REG_CPSR) & 0xff == cpsr
    assert cpu.reg_read(UC_ARM_REG_SP) == 0x0300f000
    assert cpu.reg_read(UC_ARM_REG_R8) == address
    assert all(cpu.reg_read(r) == 0x12340000 + i for i, r in enumerate(preserved))
    return cpu.reg_read(UC_ARM_REG_R9)

for base in (0x0e000000, 0x0f000000):
    for width in (8, 16, 32):
        cpu = machine(sections)
        call(cpu, symbols['flash_busReset'])
        for address, value in ((0x5555, 0xaa), (0x2aaa, 0x55), (0x5555, 0x90)):
            shift = (address % (width // 8)) * 8
            bus_access(cpu, 'store', width, base + address, value << shift)
        for id_offset, chip_id in enumerate((0xc2, 0x09)):
            assert bus_access(cpu, 'load', 8, base + id_offset) == chip_id
            half = chip_id * 0x101
            if id_offset:
                half = (half >> 8) | ((half & 255) << 24)
            assert bus_access(cpu, 'load', 16, base + id_offset) == half
            assert bus_access(cpu, 'load', 32, base + id_offset) == chip_id * 0x01010101
        passed(f'guest-flash1m-bus-id-{base:08x}-store{width}')

def fixture(failure='',nitro=False):
    cpu=machine(sections)
    disk=bytearray([0x35]*32768)
    cursor=0
    events=[]
    put(cpu,symbols['gSaveFile']+file_size_offset,len(disk))
    put(cpu,symbols['_ZN11Environment6_flagsE'],4 if nitro else 0)
    put(cpu,symbols['gGbaSaveShared']+shared_size_offset,32768)
    cpu.mem_write(symbols['gSaveData'],bytes([0x79])*32768)
    names={symbols[n]&~1:n for n in ('f_lseek','f_read','f_write','f_sync','vm_enableNestedIrqs','vm_disableNestedIrqs')}
    def hook(c,pc,size,_):
        nonlocal cursor
        if pc == symbols['sav_persistenceFault'] & ~1:
            events.append('terminal')
            c.emu_stop()
            return
        name=names.get(pc)
        if name:
            values=[c.reg_read(r) for r in REGS]
            events.append(name)
            result=0
            if name=='vm_enableNestedIrqs': c.reg_write(UC_ARM_REG_CPSR,c.reg_read(UC_ARM_REG_CPSR)&~0x80)
            elif name=='vm_disableNestedIrqs': c.reg_write(UC_ARM_REG_CPSR,c.reg_read(UC_ARM_REG_CPSR)|0x80)
            if name=='f_lseek':
                if failure=='seek': result=1
                else: cursor=values[1]
            elif name in ('f_read','f_write'):
                count=values[2]
                if failure==('read' if name=='f_read' else 'write'): result=1; count=0
                if failure==('short-read' if name=='f_read' else 'short-write'): count//=2
                assert cursor+count<=len(disk),'out-of-range FatFs request'
                if name=='f_read': c.mem_write(values[1],bytes(disk[cursor:cursor+count]))
                else: disk[cursor:cursor+count]=c.mem_read(values[1],count)
                cursor+=count
                put(c,values[3],count)
            elif name=='f_sync' and failure=='sync': result=1
            c.reg_write(UC_ARM_REG_R0,result)
            c.reg_write(UC_ARM_REG_PC,c.reg_read(UC_ARM_REG_LR))
            return
        if size==4 and not c.reg_read(UC_ARM_REG_CPSR)&32:
            op,=struct.unpack('<I',c.mem_read(pc,4))
            if op&0x0F000010==0x0E000010 and (op>>8)&15==15:
                assert not op&(1<<20),'unexpected CP15 read'
                c.reg_write(UC_ARM_REG_PC,pc+4)
    cpu.hook_add(UC_HOOK_CODE,hook)
    return cpu,disk,events

for failure in ('','seek','read','short-read'):
    for address in (0,32767,32768,0xFFFFFFFF):
        cpu,disk,events=fixture(failure)
        fatal=bool(failure) and address<32768
        value=call(cpu,symbols['sav_readSaveByteFromFile'],address,expect_fault=fatal)
        if fatal:
            assert events[-1]=='terminal'
            assert 'f_write' not in events and 'f_sync' not in events
        else:
            assert value==(0x35 if address<32768 else 255)
            assert events[0]=='vm_enableNestedIrqs' and events[-1]=='vm_disableNestedIrqs'
        if address>=32768: assert 'f_lseek' not in events
        passed(f'byte-read-{failure or "normal"}-{address}')

for failure in ('','seek','write','short-write'):
    for address in (0,32767,32768):
        cpu,disk,events=fixture(failure)
        succeeds=not failure and address<32768
        call(cpu,symbols['sav_writeSaveByteToFile'],address,0x79,expect_fault=not succeeds)
        assert disk==(bytearray([0x35])*address+bytearray([0x79])+bytearray([0x35])*(32767-address) if succeeds else bytearray([0x35])*32768)
        assert cpu.mem_read(symbols['gGbaSaveShared'],1)==bytes([0 if succeeds else 4])
        if not succeeds: assert events[-1]=='terminal' and 'f_sync' not in events
        passed(f'byte-write-{failure or "normal"}-{address}')

for failure in ('','seek','write','short-write','sync'):
    cpu,disk,events=fixture(failure)
    call(cpu,symbols['sav_initializeFileWriteScheduler'])
    before=bytes(cpu.mem_read(symbols['emu_vblankIrqSkipSaveCheckInstruction'],4))
    cpu.mem_write(symbols['gGbaSaveShared'],b'\3')
    call(cpu,symbols['sav_writeSaveToFile'],expect_fault=bool(failure))
    assert cpu.mem_read(symbols['gGbaSaveShared'],1)==bytes([4 if failure else 0])
    assert bytes(cpu.mem_read(symbols['emu_vblankIrqSkipSaveCheckInstruction'],4))==before
    if failure=='seek': assert 'f_write' not in events and 'f_sync' not in events
    if failure in ('write','short-write'): assert 'f_sync' not in events
    if not failure: assert disk==bytearray([0x79])*32768
    passed(f'deferred-{failure or "normal"}')

cpu,disk,events=fixture('sync')
call(cpu,symbols['sav_flushSaveFile'],expect_fault=True)
passed('standalone-sync-error')
for address in (0,131071,131072,0xFFFFFFFF):
    cpu,disk,events=fixture(nitro=True)
    fatal=address>=131072
    call(cpu,symbols['sav_writeSaveByteToFile'],address,0x79,expect_fault=fatal)
    if not fatal:
        assert call(cpu,symbols['sav_readSaveByteFromFile'],address)==0x79
    assert not any(e.startswith('f_') for e in events)
    passed(f'nitro-byte-bounds-{address}')

for operation in ('sav_writePendingFiles',):
    cpu,disk,events=fixture()
    cpu.mem_write(symbols['gGbaSaveShared'],b'\4')
    call(cpu,symbols[operation],0,0x79,expect_fault=True)
    assert events==['terminal'],'terminal state must block all subsequent filesystem I/O'
    passed(f'latched-no-io-{operation}')

# Place only public driver fingerprints in synthetic ROM and discover them with
# the linked matcher. With any missing operation, no guest or SWI slot may change.
operation_table = symbols['_ZZL22patchRecompiledFlash1MvE10operations']
discover = symbols['_ZL22patchRecompiledFlash1Mv']
sites = [0x02200800 + index * 32 for index in range(8)]
table = symbols['sav_swiTable']
cpu = machine(sections)
entries = [bytes(cpu.mem_read(operation_table + i * 20, 20)) for i in range(8)]
handlers = [struct.unpack_from('<I', entry, 16)[0] for entry in entries]
original = [entry[:16] for entry in entries]
alternate = original.copy()
alternate[0] = bytes.fromhex('30b591b06b4601225c1d284b28491c60')
alternate[2] = bytes.fromhex('f0b50325214c228803002a4322808024')
alternate[5] = bytes.fromhex('f0b557464e464546de46e0b52e4c2368')

def check_discovery(signatures, missing, expected, label):
    cpu = machine(sections)
    for index, site in enumerate(sites):
        if index != missing:
            cpu.mem_write(site, signatures[index])
    initial_rom = bytes(cpu.mem_read(sites[0], 256))
    initial_table = bytes(cpu.mem_read(table, 64))
    assert call(cpu, discover, budget=3000000) == int(expected), label
    if not expected:
        assert cpu.mem_read(sites[0], 256) == initial_rom
        assert cpu.mem_read(table, 64) == initial_table
    else:
        assert struct.unpack('<8I', cpu.mem_read(table, 32)) == tuple(handlers)
        for i, site in enumerate(sites):
            assert cpu.mem_read(site, 2) == struct.pack('<H', 0xdf80 + i)
    passed(label)
    return cpu

for name, signatures in [('original', original), ('alternate', alternate)]:
    for missing in range(8):
        check_discovery(signatures, missing, False, f'recompiled-flash-{name}-missing-{missing}')
    cpu = check_discovery(signatures, None, True, f'recompiled-flash-{name}-complete')

for mask in range(1, 7):
    mixed = original.copy()
    for bit, site in enumerate((0, 2, 5)):
        if mask & (1 << bit):
            mixed[site] = alternate[site]
    check_discovery(mixed, None, False, f'recompiled-flash-mixed-{mask}')

# Exercise the installed guest ABI against a synthetic 128 KiB chip. The
# nested byte-file SWIs are the seam; the handlers and guest buffers are real.
media = bytearray([0xff]) * (128 * 1024)
def file_swi(cpu, interrupt, _):
    pc = cpu.reg_read(UC_ARM_REG_PC)
    opcode = bytes(cpu.mem_read(pc - 2, 2))
    address = cpu.reg_read(UC_ARM_REG_R0)
    if opcode == bytes.fromhex('92df'):
        cpu.reg_write(UC_ARM_REG_R0, media[address])
    elif opcode == bytes.fromhex('93df'):
        media[address] = cpu.reg_read(UC_ARM_REG_R1) & 255
    else:
        assert opcode == bytes.fromhex('94df'), opcode
cpu.hook_add(UC_HOOK_INTR, file_swi)
buffer = 0x03001000
payload = bytes((i * 7 + 3) % 256 for i in range(4096))
cpu.mem_write(buffer, payload)
assert call(cpu, handlers[0]) == 0x09c2
for sector in (0, 31):
    assert call(cpu, handlers[5], sector, buffer) == 0
    assert call(cpu, handlers[2], sector, buffer) == 0
    assert call(cpu, handlers[3], sector, buffer, len(payload)) == 0
    call(cpu, handlers[1], sector, 4, buffer + 4096, 32)
    assert cpu.mem_read(buffer + 4096, 32) == payload[4:36]
    assert call(cpu, handlers[4], sector, 4095, 0xaf) == 0
    assert call(cpu, handlers[2], sector, buffer) == 0x0e000fff + ((sector & 15) << 12)
    passed(f'recompiled-flash-roundtrip-sector-{sector}')
assert call(cpu, handlers[7], 31) == 0
assert media[-4096:] == b'\xff' * 4096 and media[:32] == payload[:32]
before = bytes(media)
assert call(cpu, handlers[5], 32, buffer) == 0x80ff
assert call(cpu, handlers[7], 32) == 0x80ff
assert call(cpu, handlers[4], 31, 4096, 1) == 0x8000
assert media == before
media[-1] = 0
assert call(cpu, handlers[6], budget=3000000) == 0
assert media == b'\xff' * len(media)
passed('recompiled-flash-bounds-and-full-chip-erase')

if args.arm7:
    arm7_symbols,arm7_sections=load_elf(args.arm7)
    def symbol(fragment):
        matches=[v for k,v in arm7_symbols.items() if 'GbaSaveIpcService' in k and fragment in k]
        assert len(matches)==1,(fragment,matches)
        return matches[0]
    shared_offset=offset(args.arm7,'GbaSaveIpcService','_saveShared')
    cpu=machine(arm7_sections)
    obj,shared=0x02300000,0x02301000
    put(cpu,obj+shared_offset,shared)
    put(cpu,shared+8,32768)
    for state,expected in ((0,0),(1,1),(2,1),(3,1),(4,2)):
        cpu.mem_write(shared,bytes([state]))
        assert call(cpu,symbol('FlushSaveIfDirty'),obj)==expected
        passed(f'arm7-flush-state-{state}')
    for size in (0,32768):
        put(cpu,shared+8,size); cpu.mem_write(shared,b'\4')
        for _ in range(120): call(cpu,symbol('6Update'),obj)
        assert cpu.mem_read(shared,1)==b'\4'
        assert call(cpu,symbol('FlushSaveIfDirty'),obj)==2
        passed(f'arm7-error-latched-{size}')

report={'tests':results,'scope':__doc__}
if args.output: args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(f'PASS: {len(results)} linked save/ARM7 cases; no physical SD/concurrency claim')
