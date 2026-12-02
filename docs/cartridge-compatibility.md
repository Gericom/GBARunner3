# Cartridge saves, clocks and high-ROM execution

## FLASH1M saves

Games identified by `FLASH1M_V102` or `FLASH1M_V103` can use their own flash
driver, including drivers rebuilt with a different compiler. The bus handler
implements identification, bank selection, byte programming, sector erase and
chip erase. The two 64 KiB banks share one 128 KiB save beside the ROM.
Other save types keep their existing paths.

To inspect a storage failure, start with `FsIpcService.cpp` on ARM7 and
`Fat/FsIpc.cpp` on ARM9. An unsuccessful read must not make a ROM cache block
available to the guest. A failed save write must remain distinguishable from a
completed write.

## Cartridge clock

ARM7 reads the console clock. ARM9 exposes the cartridge GPIO clock to the
game and persists changes made by the game. A game that sets its cartridge
clock can therefore display a different time from the console. A game's
play-time counter is a separate measurement.

Keep the ROM's matching `.sav` and all `.g3rtc*` files together when making a
backup. The current clock format uses `.g3rtc2` and recovery files. A legacy
snapshot requires an explicit choice before adoption. Run
`python3 tools/rtc_migrate.py --help` for the read-only inspection and
snapshot adoption commands. Test migration on a copy of the files.

## High-ROM execution

The cache-hicode path handles execution beyond the 2 MiB linear ROM window.
When the backing SD-cache block is reused, its old JIT metadata must no longer
describe the new contents. The Thumb literal-load path also has to handle an
instruction and its literal falling on opposite sides of that window.

## Reproducing the checks

From the repository root with Python 3 and a host C++ compiler:

```sh
python3 tools/tests/test_save_fatfs_host.py
python3 tools/tests/test_storage_failure_host.py --require-fixed
python3 tools/tests/test_save_io_host.py --require-fixed
python3 tools/tests/test_rtc_calendar_host.py
python3 tools/tests/test_rtc_v2_host.py
python3 tools/tests/test_json_settings_host.py
```

For linked-code checks, initialize submodules and build with devkitARM.
The following scripts use Unicorn 2.1.4 and pyelftools 0.32:

```sh
git submodule update --init --recursive
make -C code
python3 tools/tests/test_thumb_literal_boundary_elf.py code/core/arm9/arm9.elf
```

The host tests use generated fixtures. They exercise persistence, error paths
and bank boundaries. To check audible interruptions or physical SD write
latency, run the game on hardware using copies of the original save and clock
files, then power off and confirm the saved progress after restarting.
