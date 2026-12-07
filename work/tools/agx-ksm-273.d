#!/usr/sbin/dtrace -s
/*
 * agx-ksm-273: per add64 submit, the HardwareBufferIDs allocated (USC private memory + SKSM flush ID) and the
 * contents of the channel command slots returned by requestChannelCommandCL / KSMKickQueue{AddKicks,
 * ConfigUpdate,EntrySignal}, dumped at submitCLChannel entry (the slots are filled by then).
 *
 * Run from work/agx-macos:
 *   sudo dtrace -s ../tools/agx-ksm-273.d -c "./add64 2 1000 --hold 1500" -o ../../results/agx-ksm-273.txt
 * Output stays local (machine values): never commit or publish it.
 */
#pragma D option quiet
#pragma D option bufsize=32m
#pragma D option switchrate=100hz

BEGIN { n = 0; printf("agx-ksm v1 macOS 273 target %d\n", $target); }

fbt:com.apple.AGXG17X:_ZN15AGXCommandQueue19submitCommandBufferEPK34IOGPUCommandQueueCommandBufferArgs:entry
/pid == $target/
{ n++; printf("SUBMIT %d\n", n); }

/* HardwareBufferIDManager::alloc(buf, bool*) -> id: buffer object + returned value */
fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager5allocEP21AGXHardwareBufferBasePb:entry
/pid == $target/
{ self->ab = arg1; }

fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager5allocEP21AGXHardwareBufferBasePb:return
/self->ab/
{ printf("  hwbuf alloc obj %p -> %d\n", self->ab, (int)arg1); self->ab = 0; }

fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager8completeEP21AGXHardwareBufferBaseiPj:entry
/n > 0 && n < 8 && (pid == $target || pid == 0)/
{ printf("  hwbuf complete obj %p id %d [%s]\n", arg1, (int)arg2, execname); }

fbt:com.apple.AGXG17X:_ZN11AGXFirmware23requestChannelCommandCLEPyS0_:entry
/pid == $target/
{ self->p0 = arg1; self->p0b = arg2; }

fbt:com.apple.AGXG17X:_ZN11AGXFirmware41requestChannelCommandKSMKickQueueAddKicksEPy:entry
/pid == $target/
{ self->p1 = arg1; }

fbt:com.apple.AGXG17X:_ZN11AGXFirmware45requestChannelCommandKSMKickQueueConfigUpdateEPy:entry
/pid == $target/
{ self->p2 = arg1; }

fbt:com.apple.AGXG17X:_ZN11AGXFirmware44requestChannelCommandKSMKickQueueEntrySignalEPy:entry
/pid == $target/
{ self->p3 = arg1; }

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/pid == $target && self->p1/
{
    printf("  submitCLChannel args %x %x %x\n", arg3, arg4, arg5);
    this->i = (uint32_t *)arg2;
    printf("  info   %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x\n",
        this->i[0], this->i[1], this->i[2], this->i[3], this->i[4], this->i[5], this->i[6], this->i[7], this->i[8], this->i[9], this->i[10], this->i[11], this->i[12], this->i[13], this->i[14], this->i[15]);
    printf("  CL second %p\n", *(uint64_t *)self->p0b);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/pid == $target && self->p1/
{
    this->s = *(uint64_t *)self->p0;
    this->c = (uint32_t *)this->s;
    printf("  CL     slot %p: %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x\n", this->s,
        this->c[0], this->c[1], this->c[2], this->c[3], this->c[4], this->c[5], this->c[6], this->c[7], this->c[8], this->c[9], this->c[10], this->c[11], this->c[12], this->c[13], this->c[14], this->c[15]);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/pid == $target && self->p1/
{
    this->s = *(uint64_t *)self->p1;
    this->c = (uint32_t *)this->s;
    printf("  ADD    slot %p: %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x\n", this->s,
        this->c[0], this->c[1], this->c[2], this->c[3], this->c[4], this->c[5], this->c[6], this->c[7], this->c[8], this->c[9], this->c[10], this->c[11], this->c[12], this->c[13], this->c[14], this->c[15]);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/pid == $target && self->p1/
{
    this->s = *(uint64_t *)self->p2;
    this->c = (uint32_t *)this->s;
    printf("  CONFIG slot %p: %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x\n", this->s,
        this->c[0], this->c[1], this->c[2], this->c[3], this->c[4], this->c[5], this->c[6], this->c[7], this->c[8], this->c[9], this->c[10], this->c[11], this->c[12], this->c[13], this->c[14], this->c[15]);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/pid == $target && self->p1/
{
    this->s = *(uint64_t *)self->p3;
    this->c = (uint32_t *)this->s;
    printf("  SIGNAL slot %p: %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x %08x\n", this->s,
        this->c[0], this->c[1], this->c[2], this->c[3], this->c[4], this->c[5], this->c[6], this->c[7], this->c[8], this->c[9], this->c[10], this->c[11], this->c[12], this->c[13], this->c[14], this->c[15]);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:return
/pid == $target && self->p1/
{ self->p0 = 0; self->p0b = 0; self->p1 = 0; self->p2 = 0; self->p3 = 0; }

tick-1s
/n >= 2/
{ exit(0); }

tick-30s
/n == 0/
{ printf("TIMEOUT\n"); exit(0); }
