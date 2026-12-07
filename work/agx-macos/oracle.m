// oracle: compile one Metal compute kernel from a file, run ONE dispatch, then save this process's
// GPU-tagged regions (user_tag 100), as add64 --scan does. Used to see how the AGXG17X compiler's
// output changes with one kernel property at a time (G17X_COMPUTE_PLAN.md, shader fields +0x41/+0x68).
//
// Build: clang -fobjc-arc -framework Metal -framework Foundation oracle.m -o oracle
// Run:   ./oracle KERNEL.metal FUNCTION NBUF THREADS DUMP_DIR [TG_MEM_BYTES]
//        buffer k holds floats 1000*(k+1) + i; the output (last buffer) is filled with 0xa5.
// Output stays local (Apple compiler output).
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <sys/stat.h>

static void dump_regions(const char *dir) {
    mkdir(dir, 0755);
    mach_vm_address_t addr = 0;
    mach_vm_size_t size = 0;
    for (;;) {
        vm_region_submap_info_data_64_t info;
        mach_msg_type_number_t cnt = VM_REGION_SUBMAP_INFO_COUNT_64;
        natural_t depth = 1;
        if (mach_vm_region_recurse(mach_task_self(), &addr, &size, &depth, (vm_region_recurse_info_t)&info, &cnt) != KERN_SUCCESS)
            break;
        if (info.user_tag == 100 && (info.protection & VM_PROT_READ)) {
            char path[1024];
            snprintf(path, sizeof path, "%s/r%llx-%llx.bin", dir, (unsigned long long)addr, (unsigned long long)size);
            FILE *f = fopen(path, "wb");
            if (f) { fwrite((const void *)addr, 1, size, f); fclose(f); }
        }
        addr += size;
    }
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 6) {
            fprintf(stderr, "usage: %s KERNEL.metal FUNCTION NBUF THREADS DUMP_DIR [TG_MEM_BYTES]\n", argv[0]);
            return 2;
        }
        NSString *src = [NSString stringWithContentsOfFile:@(argv[1]) encoding:NSUTF8StringEncoding error:nil];
        int nbuf = atoi(argv[3]), threads = atoi(argv[4]);
        int tgmem = argc > 6 ? atoi(argv[6]) : 0;
        if (!src || nbuf < 1 || nbuf > 16 || threads < 1 || threads > 1024) { fprintf(stderr, "bad arguments\n"); return 2; }
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        NSError *err = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:src options:nil error:&err];
        if (!lib) { fprintf(stderr, "compile: %s\n", err.localizedDescription.UTF8String); return 1; }
        id<MTLFunction> fn = [lib newFunctionWithName:@(argv[2])];
        id<MTLComputePipelineState> pso = [dev newComputePipelineStateWithFunction:fn error:&err];
        if (!pso) { fprintf(stderr, "pipeline: %s\n", err.localizedDescription.UTF8String); return 1; }
        id<MTLBuffer> buf[16];
        for (int k = 0; k < nbuf; k++) {
            buf[k] = [dev newBufferWithLength:0x4000 options:MTLResourceStorageModeShared];
            float *p = buf[k].contents;
            for (int i = 0; i < 0x1000; i++) p[i] = 1000.0f * (k + 1) + i;
        }
        memset(buf[nbuf - 1].contents, 0xa5, 0x4000);
        id<MTLCommandQueue> q = [dev newCommandQueue];
        id<MTLCommandBuffer> cb = [q commandBuffer];
        id<MTLComputeCommandEncoder> enc = [cb computeCommandEncoder];
        [enc setComputePipelineState:pso];
        for (int k = 0; k < nbuf; k++) [enc setBuffer:buf[k] offset:0 atIndex:k];
        if (tgmem) [enc setThreadgroupMemoryLength:tgmem atIndex:0];
        [enc dispatchThreadgroups:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(threads, 1, 1)];
        [enc endEncoding];
        [cb commit];
        [cb waitUntilCompleted];
        printf("oracle %s: maxTotalThreads %lu, execWidth %lu, staticTG %lu; GPU VA", argv[2],
               (unsigned long)pso.maxTotalThreadsPerThreadgroup, (unsigned long)pso.threadExecutionWidth,
               (unsigned long)pso.staticThreadgroupMemoryLength);
        for (int k = 0; k < nbuf; k++) printf(" %#llx", buf[k].gpuAddress);
        const float *o = buf[nbuf - 1].contents;
        printf("; out[0..3] %g %g %g %g\n", o[0], o[1], o[2], o[3]);
        dump_regions(argv[5]);
        return 0;
    }
}
