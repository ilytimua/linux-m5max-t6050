#!/usr/bin/env python3
"""soc/apple/rtkit: system endpoint 0x07 is CoreAnalytics (after rtkit_ep7_rx.py).

macOS RTBuddyCoreAnalyticsEndpoint uses its own message layout:
  bits 55:54 type (0/1 buffer request, 2 event), 53:52 size unit
  (1 = 4 KiB, 2 = 1 MiB, 3 = 2 MiB), 51:44 count, 43:0 IOVA.
Buffer reply: 1 << 54 | unit << 52 | count << 44 | IOVA (unit 1 below 1 MiB,
else 2); event reply: 3 << 54 | (msg & 0xffff00000000).
The generic RTKit buffer reply (type 1 at bit 52) reads as another request, so the
t6050 PMP kept waiting. Replace the handler from rtkit_ep7_rx.py.
Usage (from the kernel tree root): python3 rtkit_ep7_coreanalytics.py
"""
import pathlib
import re

c = pathlib.Path("drivers/soc/apple/rtkit.c")
s = c.read_text()
if "CoreAnalytics" in s:
    print("already patched")
    raise SystemExit

old = re.search(r"/\* RTKit protocol 12 system endpoint 0x07 .*?\n}\n", s, re.S)
assert old, "rtkit_ep7_rx.py handler not found"
new = """/*
 * System endpoint 0x07: CoreAnalytics (macOS RTBuddyCoreAnalyticsEndpoint).
 * Own layout: type 55:54 (0/1 buffer request, 2 event), size unit 53:52
 * (1 = 4 KiB, 2 = 1 MiB, 3 = 2 MiB), count 51:44, IOVA 43:0.
 */
static void apple_rtkit_sys7_rx(struct apple_rtkit *rtk, u64 msg)
{
	struct apple_rtkit_shmem *bfr = &rtk->sys7_buffer;
	unsigned int type = (msg >> 54) & 3, unit = (msg >> 52) & 3;
	u64 count = (msg >> 44) & 0xff, reply;
	size_t size = unit == 1 ? count << 12 : unit == 2 ? count << 20 :
		      unit == 3 ? count << 21 : 0;

	switch (type) {
	case 0:
	case 1:
		if (!bfr->buffer && size) {
			bfr->buffer = dma_alloc_coherent(rtk->dev, size, &bfr->iova,
							 GFP_KERNEL);
			if (!bfr->buffer) {
				dev_err(rtk->dev, "RTKit: EP07 buffer of 0x%zx failed\\n",
					size);
				return;
			}
			bfr->size = size;
		}
		if (bfr->size < SZ_1M)
			reply = 1ULL << 52 | DIV_ROUND_UP_ULL(bfr->size, SZ_4K) << 44;
		else
			reply = 2ULL << 52 | DIV_ROUND_UP_ULL(bfr->size, SZ_1M) << 44;
		reply |= 1ULL << 54 | (bfr->iova & GENMASK_ULL(43, 0));
		dev_info(rtk->dev, "RTKit: EP07 CoreAnalytics buffer %llx -> %llx\\n",
			 msg, reply);
		apple_rtkit_send_message(rtk, APPLE_RTKIT_EP_SYS7, reply, NULL, false);
		break;
	case 2:
		reply = 3ULL << 54 | (msg & 0xffff00000000ULL);
		dev_dbg(rtk->dev, "RTKit: EP07 CoreAnalytics event %llx\\n", msg);
		apple_rtkit_send_message(rtk, APPLE_RTKIT_EP_SYS7, reply, NULL, false);
		break;
	default:
		dev_info(rtk->dev, "RTKit: EP07 message %llx\\n", msg);
	}
}
"""
s = s[:old.start()] + new + s[old.end():]
c.write_text(s)
print("patched", c)
