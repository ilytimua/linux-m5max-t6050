#!/usr/bin/env python3
"""mfd/macsmc: trace notifications on t6050.

The SMC firmware logs "SMC HID Event: 01 06 01/00" for power button presses,
but macsmc-input never sees an event. Log the result of the NTAP write
(notifications on) and every notification and unexpected message.
Usage (from the kernel tree root): python3 macsmc_event_trace.py
"""
p = "drivers/mfd/macsmc.c"
s = open(p).read()

if "NTAP write" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	/* Enable notifications */
	apple_smc_write_flag(smc, SMC_KEY(NTAP), true);""", """	/* Enable notifications */
	ret = apple_smc_write_flag(smc, SMC_KEY(NTAP), true);
	dev_info(smc->dev, "NTAP write: %d, %u keys\\n", ret, smc->key_count);""")

sub("""	blocking_notifier_call_chain(&smc->event_handlers, FIELD_GET(SMC_DATA, message), NULL);
}""", """	dev_info(smc->dev, "notification 0x%llx\\n", FIELD_GET(SMC_DATA, message));
	blocking_notifier_call_chain(&smc->event_handlers, FIELD_GET(SMC_DATA, message), NULL);
}""")

open(p, "w").write(s)
print("patched", p)
