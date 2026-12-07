// add64: the smallest Metal compute job, the same shape as Gravity's first compute
// (out[i] = a[i] + b[i], 64 floats, one threadgroup), for capturing what the macOS AGXG17X
// driver hands the firmware. Inputs carry recognizable values so they can be found in dumps.
//
// Build: clang -fobjc-arc -framework Metal -framework Foundation add64.m -o add64
// Run:   ./add64 [repeats] [delay_ms_before_first] [--scan [DIR]] [--hold MS] [--encoders N] [--manifest FILE]   (default 1 dispatch, 3000 ms delay so
//        dtrace can be attached; prints the PID first)
// --encoders N (1..64): N compute encoders in ONE command buffer, each with its own a/b/out buffers
//        (a[i] = 1000 + 64k + i, b[i] = 0.25 i + k), the multi-dispatch shape of Gravity's suite.
// --manifest FILE: write "k va_a va_b va_out" per encoder (for agx_multi_parse.py).
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <unistd.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <sys/stat.h>

// --scan [DIR]: after the dispatch, search this process's readable memory for the buffers' GPU VAs (the
// user-space driver's argument/resource tables and command streams live in IOKit-mapped regions).
static const char *dump_dir;
enum { MAXENC = 64 };
static uint64_t scan_vas[3 * MAXENC];
static int scan_nva;

static void scan_for(void) {
    mach_vm_address_t addr = 0;
    mach_vm_size_t size = 0;
    for (;;) {
        vm_region_submap_info_data_64_t info;
        mach_msg_type_number_t cnt = VM_REGION_SUBMAP_INFO_COUNT_64;
        natural_t depth = 1;
        if (mach_vm_region_recurse(mach_task_self(), &addr, &size, &depth, (vm_region_recurse_info_t)&info, &cnt) != KERN_SUCCESS)
            break;
        if (dump_dir && info.user_tag == 100 && (info.protection & VM_PROT_READ)) {
            char path[1024];
            snprintf(path, sizeof path, "%s/r%llx-%llx.bin", dump_dir, (unsigned long long)addr, (unsigned long long)size);
            FILE *f = fopen(path, "wb");
            if (f) { fwrite((const void *)addr, 1, size, f); fclose(f); }
        }
        if ((info.protection & VM_PROT_READ) && size < (1ull << 32)) {
            const uint64_t *q = (const uint64_t *)addr;
            for (mach_vm_size_t i = 0; i < size / 8; i++) {
                uint64_t v = q[i];
                int hit = 0;
                for (int k = 0; k < scan_nva && !hit; k++) hit = v == scan_vas[k];
                if (hit)
                    printf("HIT region %#llx size %#llx tag %u off %#llx val %#llx\n", (unsigned long long)addr,
                           (unsigned long long)size, info.user_tag, (unsigned long long)(i * 8), (unsigned long long)v);
            }
        }
        addr += size;
    }
}

static NSString *const kSource =
    @"#include <metal_stdlib>\n"
     "using namespace metal;\n"
     "kernel void add64(device const float *a [[buffer(0)]],\n"
     "                  device const float *b [[buffer(1)]],\n"
     "                  device float *out [[buffer(2)]],\n"
     "                  uint i [[thread_position_in_grid]]) {\n"
     "    out[i] = a[i] + b[i];\n"
     "}\n";

int main(int argc, char **argv) {
    @autoreleasepool {
        int repeats = argc > 1 ? atoi(argv[1]) : 1;
        int delay_ms = argc > 2 ? atoi(argv[2]) : 3000;
        // --scan [DIR]: search own memory for the buffers' GPU VAs (DIR: also save tag-100 GPU regions);
        // --hold MS: stay alive MS after the work (dtrace -c ends with the process).
        int scan = 0, hold_ms = 0, nenc = 1;
        const char *manifest = NULL;
        for (int i = 3; i < argc; i++) {
            if (!strcmp(argv[i], "--scan")) {
                scan = 1;
                if (i + 1 < argc && strncmp(argv[i + 1], "--", 2)) dump_dir = argv[++i];
            } else if (!strcmp(argv[i], "--hold") && i + 1 < argc) {
                hold_ms = atoi(argv[++i]);
            } else if (!strcmp(argv[i], "--encoders") && i + 1 < argc) {
                nenc = atoi(argv[++i]);
            } else if (!strcmp(argv[i], "--manifest") && i + 1 < argc) {
                manifest = argv[++i];
            }
        }
        if (nenc < 1 || nenc > MAXENC) { fprintf(stderr, "encoders must be 1..%d\n", MAXENC); return 1; }
        printf("add64 pid %d\n", getpid());
        fflush(stdout);

        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        if (!dev) { fprintf(stderr, "no Metal device\n"); return 1; }
        printf("device: %s\n", dev.name.UTF8String);

        NSError *err = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:kSource options:nil error:&err];
        if (!lib) { fprintf(stderr, "compile: %s\n", err.localizedDescription.UTF8String); return 1; }
        id<MTLComputePipelineState> pso =
            [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"add64"] error:&err];
        if (!pso) { fprintf(stderr, "pipeline: %s\n", err.localizedDescription.UTF8String); return 1; }

        enum { N = 64 };
        id<MTLBuffer> A[MAXENC], B[MAXENC], O[MAXENC];
        for (int k = 0; k < nenc; k++) {
            A[k] = [dev newBufferWithLength:0x4000 options:MTLResourceStorageModeShared];
            B[k] = [dev newBufferWithLength:0x4000 options:MTLResourceStorageModeShared];
            O[k] = [dev newBufferWithLength:0x4000 options:MTLResourceStorageModeShared];
            float *pa = A[k].contents, *pb = B[k].contents;
            for (int i = 0; i < N; i++) {
                pa[i] = 1000.0f + 64 * k + i;   // 0x447a0000 + ...: easy to spot
                pb[i] = 0.25f * i + k;
            }
            memset(O[k].contents, 0xa5, 0x4000);
        }
        id<MTLCommandQueue> q = [dev newCommandQueue];

        usleep((useconds_t)delay_ms * 1000);
        int bad = 0;
        for (int r = 0; r < repeats; r++) {
            for (int k = 0; k < nenc; k++) memset(O[k].contents, 0xa5, 0x4000);
            id<MTLCommandBuffer> cb = [q commandBuffer];
            for (int k = 0; k < nenc; k++) {
                id<MTLComputeCommandEncoder> enc = [cb computeCommandEncoder];
                [enc setComputePipelineState:pso];
                [enc setBuffer:A[k] offset:0 atIndex:0];
                [enc setBuffer:B[k] offset:0 atIndex:1];
                [enc setBuffer:O[k] offset:0 atIndex:2];
                [enc dispatchThreadgroups:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(N, 1, 1)];
                [enc endEncoding];
            }
            [cb commit];
            [cb waitUntilCompleted];
            for (int k = 0; k < nenc; k++) {
                const float *pa = A[k].contents, *pb = B[k].contents, *po = O[k].contents;
                for (int i = 0; i < N; i++)
                    if (po[i] != pa[i] + pb[i]) bad++;
            }
        }
        printf("CPU a %p b %p out %p\n", A[0].contents, B[0].contents, O[0].contents);
        printf("command buffers %d x %d encoder(s), wrong words %d, GPU VA a %#llx b %#llx out %#llx\n", repeats, nenc,
               bad, A[0].gpuAddress, B[0].gpuAddress, O[0].gpuAddress);
        FILE *mf = manifest ? fopen(manifest, "w") : NULL;
        for (int k = 0; k < nenc; k++) {
            scan_vas[scan_nva++] = A[k].gpuAddress;
            scan_vas[scan_nva++] = B[k].gpuAddress;
            scan_vas[scan_nva++] = O[k].gpuAddress;
            if (mf) fprintf(mf, "%d %#llx %#llx %#llx\n", k, A[k].gpuAddress, B[k].gpuAddress, O[k].gpuAddress);
        }
        if (mf) fclose(mf);
        if (dump_dir) mkdir(dump_dir, 0755);
        if (scan) scan_for();
        fflush(stdout);
        if (hold_ms) usleep((useconds_t)hold_ms * 1000);
        return bad != 0;
    }
}
