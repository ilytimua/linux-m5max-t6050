#!/usr/sbin/dtrace -s
/*
 * agx-devctl-273: body (0x40 bytes) and kernel stack of every AGXFirmware::submitDeviceControl entry, plus
 * the HardwareBufferIDManager complete/alloc and USCPrivMemFList complete calls around it, from add64's first
 * submit until 1.5 s later. Goal: which device-control command macOS 27.3 sends after each compute completion.
 *
 * Run from work/agx-macos:
 *   sudo dtrace -s ../tools/agx-devctl-273.d -c "./add64 2 1000 --hold 1500" -o ../../results/agx-devctl-273.txt
 * Output stays local (machine values): never commit or publish it.
 */
#pragma D option quiet
#pragma D option bufsize=32m
#pragma D option switchrate=100hz
#pragma D option stackframes=12

BEGIN { armed = 0; t0 = 0; printf("agx-devctl v1 macOS 273 target %d\n", $target); }

fbt:com.apple.AGXG17X:_ZN15AGXCommandQueue19submitCommandBufferEPK34IOGPUCommandQueueCommandBufferArgs:entry
/pid == $target/
{
    t0 = armed ? t0 : timestamp; armed = 1;
    printf("%9d SUBMIT pid %d\n", (timestamp - t0) / 1000, pid);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware19submitDeviceControlEP33AGFIAcceleratorDeviceControlEntryjPj:entry
/armed && timestamp - t0 < 1500000000/
{
    this->e = (uint32_t *)arg1;
    printf("%9d DEVCTL %s[%d] count %d flags-ptr %p\n", (timestamp - t0) / 1000, execname, pid, arg2, arg3);
    printf("  %08x %08x %08x %08x %08x %08x %08x %08x\n", this->e[0], this->e[1], this->e[2], this->e[3],
        this->e[4], this->e[5], this->e[6], this->e[7]);
    printf("  %08x %08x %08x %08x %08x %08x %08x %08x\n", this->e[8], this->e[9], this->e[10], this->e[11],
        this->e[12], this->e[13], this->e[14], this->e[15]);
    stack();
    self->dc = 1;
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware19submitDeviceControlEP33AGFIAcceleratorDeviceControlEntryjPj:return
/self->dc/
{ printf("  -> ret %x\n", arg1); self->dc = 0; }

fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager8completeEP21AGXHardwareBufferBaseiPj:entry,
fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager5allocEP21AGXHardwareBufferBasePb:entry,
fbt:com.apple.AGXG17X:_ZN18AGXUSCPrivMemFList23completeBufferResourcesEb:entry,
fbt:com.apple.AGXG17X:_ZN11AGXFirmware15submitCLChannelEP10AGXChannelRK22_AGXChannelSubmitInfo_jjb:entry
/armed && timestamp - t0 < 1500000000 && (pid == $target || pid == 0)/
{
    printf("%9d %s[%d] %s %x %x\n", (timestamp - t0) / 1000, execname, pid, probefunc, arg2, arg3);
}

tick-100ms
/armed && timestamp - t0 > 1600000000/
{ printf("DONE\n"); exit(0); }

tick-30s
/!armed/
{ printf("TIMEOUT: add64 never submitted\n"); exit(0); }
