#!/usr/bin/env python3
"""arm64: idle=wfisave, a WFI idle for cores that lose register state in WFI (t6050).

On M4 and later Apple cores the CYC_OVRD WFI mode cannot be changed (the
sysregs are locked), and WFI behaves like the old "deep WFI": general purpose
registers are not retained. idle=nop avoided that by never sleeping, which
keeps every idle core spinning at full power (the machine gets hot).

idle=wfisave does what m1n1's _deep_wfi_helper does: save the callee-saved
registers (and SP_EL0 / TPIDR registers, to be safe) on the stack, WFI,
restore. Before that, the FP/SIMD/SVE/SME state of the last task is saved and
flushed so it is reloaded from memory on return to user space.
Usage (from the kernel tree root): python3 wfi_save_idle.py
"""
import pathlib

p = pathlib.Path("arch/arm64/kernel/idle.c")
s = p.read_text()
if "ARM64_IDLE_WFI_SAVE" in s:
    print("already patched")
    raise SystemExit


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub("#include <asm/sysreg.h>\n",
    "#include <asm/sysreg.h>\n#include <asm/fpsimd.h>\n")

sub("    ARM64_IDLE_NOP,\n", "    ARM64_IDLE_NOP,\n    ARM64_IDLE_WFI_SAVE,\n")

sub('''	else if (!strcmp(arg, "nop"))
		idle = ARM64_IDLE_NOP;''', '''	else if (!strcmp(arg, "nop"))
		idle = ARM64_IDLE_NOP;
	else if (!strcmp(arg, "wfisave"))
		idle = ARM64_IDLE_WFI_SAVE;''')

sub('''/*
 *	cpu_do_idle()''', '''/*
 * WFI for cores that do not retain register state in WFI (Apple M4+, where
 * the WFI mode in CYC_OVRD is locked). Same idea as m1n1's _deep_wfi_helper.
 * SP itself is retained.
 */
void arm64_wfi_save(void);
asm(
	".pushsection .cpuidle.text, \\"ax\\"\\n"
	".type arm64_wfi_save, %function\\n"
	"arm64_wfi_save:\\n"
	"	stp	x29, x30, [sp, #-16]!\\n"
	"	stp	x27, x28, [sp, #-16]!\\n"
	"	stp	x25, x26, [sp, #-16]!\\n"
	"	stp	x23, x24, [sp, #-16]!\\n"
	"	stp	x21, x22, [sp, #-16]!\\n"
	"	stp	x19, x20, [sp, #-16]!\\n"
	"	mrs	x0, sp_el0\\n"
	"	stp	x18, x0, [sp, #-16]!\\n"
	"	mrs	x0, tpidr_el1\\n"
	"	mrs	x1, tpidr_el0\\n"
	"	stp	x0, x1, [sp, #-16]!\\n"
	"	mrs	x0, tpidrro_el0\\n"
	"	str	x0, [sp, #-16]!\\n"
	"	dsb	sy\\n"
	"	wfi\\n"
	"	ldr	x0, [sp], #16\\n"
	"	msr	tpidrro_el0, x0\\n"
	"	ldp	x0, x1, [sp], #16\\n"
	"	msr	tpidr_el1, x0\\n"
	"	msr	tpidr_el0, x1\\n"
	"	ldp	x18, x0, [sp], #16\\n"
	"	msr	sp_el0, x0\\n"
	"	ldp	x19, x20, [sp], #16\\n"
	"	ldp	x21, x22, [sp], #16\\n"
	"	ldp	x23, x24, [sp], #16\\n"
	"	ldp	x25, x26, [sp], #16\\n"
	"	ldp	x27, x28, [sp], #16\\n"
	"	ldp	x29, x30, [sp], #16\\n"
	"	isb\\n"
	"	ret\\n"
	".size arm64_wfi_save, . - arm64_wfi_save\\n"
	".popsection\\n"
);

/*
 *	cpu_do_idle()''')

sub('''	} else if (idle == ARM64_IDLE_YIELD) {''', '''	} else if (idle == ARM64_IDLE_WFI_SAVE) {
		/* FP/SIMD/SVE/SME registers are not retained either */
		instrumentation_begin();
		fpsimd_save_and_flush_cpu_state();
		instrumentation_end();
		arm64_wfi_save();
	} else if (idle == ARM64_IDLE_YIELD) {''')

p.write_text(s)
print("patched", p)
