#!/usr/sbin/dtrace -s
/*
 * agx-fwcalls-273: every AGXFirmware:: call (entry, first 6 args, caller process) from add64's first
 * AGXCommandQueue::submitCommandBuffer until 1.5 s later, to see what the macOS 27.3 driver sends the GPU
 * firmware before, between and after consecutive compute command buffers.
 *
 * Run from work/agx-macos:
 *   sudo dtrace -s ../tools/agx-fwcalls-273.d -c "./add64 2 1000 --hold 1500" -o ../../results/agx-fwcalls-273.txt
 * Output stays local (machine values): never commit or publish it.
 */
#pragma D option quiet
#pragma D option bufsize=64m
#pragma D option switchrate=100hz
#pragma D option dynvarsize=16m

BEGIN { armed = 0; t0 = 0; printf("agx-fwcalls v1 macOS 273 target %d\n", $target); }

fbt:com.apple.AGXG17X:_ZN15AGXCommandQueue19submitCommandBufferEPK34IOGPUCommandQueueCommandBufferArgs:entry
/pid == $target/
{
    t0 = armed ? t0 : timestamp; armed = 1;
    printf("%9d SUBMIT pid %d queue %p\n", (timestamp - t0) / 1000, pid, arg0);
}

fbt:com.apple.AGXG17X:_ZN11AGXFirmware*:entry
/armed && timestamp - t0 < 1500000000/
{
    printf("%9d %s[%d] %s %x %x %x %x %x\n", (timestamp - t0) / 1000, execname, pid, probefunc,
        arg1, arg2, arg3, arg4, arg5);
}

fbt:com.apple.AGXG17X:_ZN26AGXHardwareBufferIDManager*:entry,
fbt:com.apple.AGXG17X:_ZN18AGXUSCPrivMemFList*:entry
/armed && timestamp - t0 < 1500000000/
{
    printf("%9d %s[%d] %s %x %x %x\n", (timestamp - t0) / 1000, execname, pid, probefunc, arg1, arg2, arg3);
}

tick-100ms
/armed && timestamp - t0 > 1600000000/
{ printf("DONE\n"); exit(0); }

tick-30s
/!armed/
{ printf("TIMEOUT: add64 never submitted\n"); exit(0); }
