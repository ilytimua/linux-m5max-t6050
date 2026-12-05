#!/usr/bin/env python3
"""soc/apple/pmp: cold boot when the PMP CPU was halted.

On M1 Pro/Max iBoot leaves the PMP running (asleep), so the driver wakes it
(apple_rtkit_wake sends IOP power state INIT first). In raw boot mode on t6050
the PMP CPU is halted: after setting the run bit the firmware boots from
scratch (HELLO, EPMAP) and acks the power state on its own; the early INIT
request leaves it waiting (probe timed out with -ETIME). Use apple_rtkit_boot
in that case.
Usage (from the kernel tree root): python3 pmp_cold_boot.py
"""
p = "drivers/soc/apple/pmp.rs"
s = open(p).read()
if "was_running" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""    fn start_cpu(&self, dev: &platform::Device<Core>) -> Result<()> {
        let asc_mmio = self.asc_mmio.access(dev.as_ref())?.relaxed();
        let val = asc_mmio.read32(CPU_CONTROL);
        asc_mmio.write32(val | CPU_RUN, CPU_CONTROL);
        Ok(())
    }
    fn start(&self) -> Result<()> {
        let mut guard = self.rtkit.lock();
        let mut rtk = guard.as_mut().as_pin_mut().unwrap();
        rtk.as_mut().wake()?;
        rtk.start_endpoint(PMP_ENDPOINT)
    }""", """    /// Sets the run bit; returns whether the CPU was already running.
    fn start_cpu(&self, dev: &platform::Device<Core>) -> Result<bool> {
        let asc_mmio = self.asc_mmio.access(dev.as_ref())?.relaxed();
        let val = asc_mmio.read32(CPU_CONTROL);
        asc_mmio.write32(val | CPU_RUN, CPU_CONTROL);
        Ok(val & CPU_RUN != 0)
    }
    fn start(&self, was_running: bool) -> Result<()> {
        let mut guard = self.rtkit.lock();
        let mut rtk = guard.as_mut().as_pin_mut().unwrap();
        if was_running {
            rtk.as_mut().wake()?;
        } else {
            // Cold start (t6050 raw boot): the firmware acks the power state itself.
            rtk.as_mut().boot()?;
        }
        rtk.start_endpoint(PMP_ENDPOINT)
    }""")
sub("""        data.start_cpu(pdev)?;
        data.start()?;""", """        let was_running = data.start_cpu(pdev)?;
        data.start(was_running)?;""")
open(p, "w").write(s)
print("patched", p)
