#include <metal_stdlib>
using namespace metal;
kernel void k(device const float *a0 [[buffer(0)]], device const float *a1 [[buffer(1)]], device const float *a2 [[buffer(2)]], device const float *a3 [[buffer(3)]], device const float *a4 [[buffer(4)]], device const float *a5 [[buffer(5)]], device const float *a6 [[buffer(6)]], device const float *a7 [[buffer(7)]], device float *out [[buffer(8)]], uint i [[thread_position_in_grid]]) { out[i] = a0[i]+a1[i]+a2[i]+a3[i]+a4[i]+a5[i]+a6[i]+a7[i]; }
