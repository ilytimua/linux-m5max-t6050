#!/usr/bin/env python3
"""soc/apple/rtkit: also start system endpoint 0x07.

Newer RTKit firmware (protocol version 12, e.g. the t6050 PMP) advertises a
system endpoint 0x07 and never acks the IOP power state until it is started,
like the other system endpoints ("without starting these RTKit refuses to boot").
Messages on it are only logged.
Usage (from the kernel tree root): python3 rtkit_ep7.py
"""
p = "drivers/soc/apple/rtkit.c"
s = open(p).read()
if "APPLE_RTKIT_EP_SYS7" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	APPLE_RTKIT_EP_IOREPORT = 4,
""", """	APPLE_RTKIT_EP_IOREPORT = 4,
	APPLE_RTKIT_EP_SYS7 = 7,
""")
sub("""		case APPLE_RTKIT_EP_OSLOG:
		case APPLE_RTKIT_EP_TRACEKIT:
			dev_dbg(rtk->dev,""", """		case APPLE_RTKIT_EP_OSLOG:
		case APPLE_RTKIT_EP_TRACEKIT:
		case APPLE_RTKIT_EP_SYS7:
			dev_dbg(rtk->dev,""")
open(p, "w").write(s)
print("patched", p)
