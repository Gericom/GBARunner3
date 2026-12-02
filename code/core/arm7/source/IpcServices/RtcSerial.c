#include <nds.h>
#include <libtwl/sio/sio.h>

// Between bytes SCK is already high. Changing the SIO direction must leave
// SCK high until the first bit is ready. Two writes with SCK low otherwise
// advance DS RTC implementations that sample every low write twice.
static inline void setRtcPinsBetweenBytes(u32 direction, u32 data)
{
    if (data & RCNT1_DATA_RTC_CS)
        data |= RCNT1_DATA_RTC_SCK;
    sio_setRtcPins(direction, data);
}

// Build the pinned libtwl RTC driver with this one pin-setup correction.
// Its register initialization, transfer delays and bit routines stay shared.
#define sio_setRtcPins setRtcPinsBetweenBytes
#include "../../../../libs/libtwl/libtwl7/source/sio/sioRtc.c"
