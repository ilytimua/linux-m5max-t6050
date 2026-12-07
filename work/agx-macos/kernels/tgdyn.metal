#include <metal_stdlib>
using namespace metal;
kernel void k(device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float *out [[buffer(2)]], threadgroup float *tmp [[threadgroup(0)]], uint i [[thread_position_in_grid]], uint t [[thread_index_in_threadgroup]]) {
  tmp[t] = a[i]; threadgroup_barrier(mem_flags::mem_threadgroup); out[i] = tmp[63 - (t & 63)] + b[i]; }
