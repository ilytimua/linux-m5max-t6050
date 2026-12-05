#!/usr/bin/env python3
"""soc/apple/rtkit: handle system endpoint 0x07 like ioreport (after rtkit_ep7.py).

The t6050 PMP (RTKit protocol 12) asks for a buffer on endpoint 0x07 right after
the endpoint is started (0x0010200000000000: type 1 = buffer request, size 2) and
waits for it before acking the IOP power state. Allocate it like the ioreport
buffer; ACK (echo) other messages, logging them.
Usage (from the kernel tree root): python3 rtkit_ep7_rx.py
"""
import pathlib

c = pathlib.Path("drivers/soc/apple/rtkit.c")
h = pathlib.Path("drivers/soc/apple/rtkit-internal.h")
s = c.read_text()
hs = h.read_text()
if "sys7_buffer" in s:
    print("already patched")
    raise SystemExit

def sub(text, old, new, count=1):
    assert text.count(old) == count, old
    return text.replace(old, new)

hs = sub(hs, "\tstruct apple_rtkit_shmem ioreport_buffer;\n",
         "\tstruct apple_rtkit_shmem ioreport_buffer;\n\tstruct apple_rtkit_shmem sys7_buffer;\n")

s = sub(s, "static void apple_rtkit_syslog_rx_init(struct apple_rtkit *rtk, u64 msg)\n",
"""/* RTKit protocol 12 system endpoint 0x07 (t6050 PMP): buffer request, then ACKs */
static void apple_rtkit_sys7_rx(struct apple_rtkit *rtk, u64 msg)
{
	u8 type = FIELD_GET(APPLE_RTKIT_SYSLOG_TYPE, msg);

	switch (type) {
	case APPLE_RTKIT_BUFFER_REQUEST:
		dev_info(rtk->dev, "RTKit: EP07 buffer request %llx\\n", msg);
		apple_rtkit_common_rx_get_buffer(rtk, &rtk->sys7_buffer,
						 APPLE_RTKIT_EP_SYS7, msg);
		break;
	default:
		dev_info(rtk->dev, "RTKit: EP07 message %llx (ACKed)\\n", msg);
		apple_rtkit_send_message(rtk, APPLE_RTKIT_EP_SYS7, msg, NULL,
					 false);
	}
}

static void apple_rtkit_syslog_rx_init(struct apple_rtkit *rtk, u64 msg)
""")
s = sub(s, """	case APPLE_RTKIT_EP_OSLOG:
		apple_rtkit_oslog_rx(rtk, rtk_work->msg);
		break;
""", """	case APPLE_RTKIT_EP_OSLOG:
		apple_rtkit_oslog_rx(rtk, rtk_work->msg);
		break;
	case APPLE_RTKIT_EP_SYS7:
		apple_rtkit_sys7_rx(rtk, rtk_work->msg);
		break;
""")
s = sub(s, "\tapple_rtkit_free_buffer(rtk, &rtk->ioreport_buffer);\n",
        "\tapple_rtkit_free_buffer(rtk, &rtk->ioreport_buffer);\n\tapple_rtkit_free_buffer(rtk, &rtk->sys7_buffer);\n", 2)
c.write_text(s)
h.write_text(hs)
print("patched", c, h)
