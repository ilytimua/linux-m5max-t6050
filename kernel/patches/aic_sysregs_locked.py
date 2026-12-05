#!/usr/bin/env python3
"""irqchip/apple-aic: skip writes to locked Apple sysregs (M4/M5).

On t6050 writing SYS_IMP_APL_VM_TMR_FIQ_ENA_EL2 is an undefined instruction
(m1n1: apple_sysregs_unlocked = false). Apple cores cannot run nVHE, so the
kernel stays at EL2 and aic_init_cpu() hits it. With "apple,sysregs-locked"
on the AIC node the per-CPU IMP sysreg masking is skipped.
Usage (from the kernel tree root): python3 aic_sysregs_locked.py
"""
p = "drivers/irqchip/irq-apple-aic.c"
s = open(p).read()

if "aic_sysregs_locked" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("static DEFINE_STATIC_KEY_TRUE(use_fast_ipi);",
    "static DEFINE_STATIC_KEY_TRUE(use_fast_ipi);\n"
    "/* M4+: Apple IMP sysregs are locked against writes by the firmware */\n"
    "static bool aic_sysregs_locked;")

sub("""	/* EL2-only (VHE mode) IRQ sources */
	if (is_kernel_in_hyp_mode()) {""",
    """	/* EL2-only (VHE mode) IRQ sources */
	if (is_kernel_in_hyp_mode() && !aic_sysregs_locked) {""")

sub("""	/* PMC FIQ */
	sysreg_clear_set_s(SYS_IMP_APL_PMCR0_EL1, PMCR0_IMODE | PMCR0_IACT,
			   FIELD_PREP(PMCR0_IMODE, PMCR0_IMODE_OFF));

	/* Uncore PMC FIQ */
	if (static_branch_likely(&use_fast_ipi)) {""",
    """	/* PMC FIQ */
	if (!aic_sysregs_locked)
		sysreg_clear_set_s(SYS_IMP_APL_PMCR0_EL1, PMCR0_IMODE | PMCR0_IACT,
				   FIELD_PREP(PMCR0_IMODE, PMCR0_IMODE_OFF));

	/* Uncore PMC FIQ */
	if (static_branch_likely(&use_fast_ipi) && !aic_sysregs_locked) {""")

sub("""	irqc->info = *(struct aic_info *)match->data;
""",
    """	irqc->info = *(struct aic_info *)match->data;

	aic_sysregs_locked = of_property_read_bool(node, "apple,sysregs-locked");
	if (aic_sysregs_locked)
		pr_info("AIC: Apple sysregs locked, skipping per-CPU IMP sysreg setup\\n");
""")

open(p, "w").write(s)
print("patched")
