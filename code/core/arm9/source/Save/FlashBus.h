#pragma once
#include "common.h"

extern "C" u32 flash_busRead8(u32 address);
extern "C" void flash_busWrite8(u32 address, u32 data);
extern "C" void flash_busReset();
