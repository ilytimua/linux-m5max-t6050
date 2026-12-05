#!/usr/bin/env python3
"""mfd/macsmc: quiet the t6050 bring-up trace once the battery works.

SMC key/SRAM trace and notification log become dev_dbg (no pause); enable
with macsmc.dyndbg=+p. The NTAP line and the shmem buffer addresses stay at
info level (one line each at boot).
Usage (from the kernel tree root, after macsmc_sram64.py):
python3 macsmc_quiet.py
"""
p = "drivers/mfd/macsmc.c"
s = open(p).read()

if "trace: %s %p4ch w%zu r%zu\\n\", what, &key, wsize, rsize);\n}" in s and "dev_dbg(smc->dev, \"trace" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	dev_info(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);
	msleep(20);""", """	dev_dbg(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);""")
sub("""	dev_info(smc->dev, "notification 0x%llx\\n", FIELD_GET(SMC_DATA, message));""",
    """	dev_dbg(smc->dev, "notification 0x%llx\\n", FIELD_GET(SMC_DATA, message));""")

open(p, "w").write(s)
print("patched", p)
