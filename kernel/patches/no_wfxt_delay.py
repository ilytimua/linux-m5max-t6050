#!/usr/bin/env python3
"""arm64: honour arm64.nowfxt in __delay() (t6050 SMP).

On M4 and later Apple cores WFI and WFIT lose register state. idle=nop keeps
the idle loop off WFI, but __delay() still sleeps in WFIT/WFET whenever the
CPU reports FEAT_WFxT. This tree has no "arm64.nowfxt" override, so the
parameter that m1n1 passes was ignored; with 18 cores running, a delay could
come back with corrupted registers (seen as an SRCU NULL dereference).
With arm64.nowfxt on the command line, __delay() uses the event-stream WFE
loop or a plain busy wait instead.
Usage (from the kernel tree root): python3 no_wfxt_delay.py
"""
import pathlib

p = pathlib.Path("arch/arm64/lib/delay.c")
s = p.read_text()
if "delay_nowfxt" in s:
    print("already patched")
    raise SystemExit

old_fn = "void __delay(unsigned long cycles)\n{"
new_fn = '''/* arm64.nowfxt: Apple M4+ cores lose register state in WFIT */
static bool delay_nowfxt __ro_after_init;

static int __init parse_nowfxt(char *arg)
{
	delay_nowfxt = true;
	return 0;
}
early_param("arm64.nowfxt", parse_nowfxt);

void __delay(unsigned long cycles)
{'''
assert s.count(old_fn) == 1
s = s.replace(old_fn, new_fn)

old_if = "\tif (alternative_has_cap_unlikely(ARM64_HAS_WFXT)) {"
new_if = "\tif (!delay_nowfxt && alternative_has_cap_unlikely(ARM64_HAS_WFXT)) {"
assert s.count(old_if) == 1
s = s.replace(old_if, new_if)

p.write_text(s)
print("patched", p)
