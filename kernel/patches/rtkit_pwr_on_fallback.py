#!/usr/bin/env python3
"""soc/apple/rtkit: cold boot fallback - request IOP power state ON.

The t6050 PMP (RTKit protocol 12) boots from scratch, gets its buffers, and then
waits: it never acks the IOP power state on its own like older firmware. If no
ack came within the normal timeout, send SET_IOP_PWR_STATE ON and wait longer.
Only runs after a timeout, so other coprocessors are unaffected.
Usage (from the kernel tree root): python3 rtkit_pwr_on_fallback.py
"""
p = "drivers/soc/apple/rtkit.c"
s = open(p).read()
if "IOP power state ACK, requesting ON" in s:
    print("already patched")
    raise SystemExit

old = """	dev_dbg(rtk->dev, "RTKit: waiting for IOP power state ACK\\n");
	ret = apple_rtkit_wait_for_completion(&rtk->iop_pwr_ack_completion);
	if (ret)
		return ret;
"""
new = """	dev_dbg(rtk->dev, "RTKit: waiting for IOP power state ACK\\n");
	ret = apple_rtkit_wait_for_completion(&rtk->iop_pwr_ack_completion);
	if (ret == -ETIME) {
		/* newer firmware (protocol 12) waits for an explicit request */
		dev_info(rtk->dev, "RTKit: no IOP power state ACK, requesting ON\\n");
		ret = apple_rtkit_management_send(rtk,
				APPLE_RTKIT_MGMT_SET_IOP_PWR_STATE,
				FIELD_PREP(APPLE_RTKIT_MGMT_PWR_STATE,
					   APPLE_RTKIT_PWR_STATE_ON));
		if (ret)
			return ret;
		ret = wait_for_completion_interruptible_timeout(
			&rtk->iop_pwr_ack_completion, msecs_to_jiffies(5000));
		ret = ret < 0 ? ret : ret == 0 ? -ETIME : 0;
		dev_info(rtk->dev, "RTKit: IOP power state after ON request: 0x%x (%d)\\n",
			 rtk->iop_power_state, ret);
	}
	if (ret)
		return ret;
"""
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
print("patched", p)
