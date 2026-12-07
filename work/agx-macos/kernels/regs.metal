#include <metal_stdlib>
using namespace metal;
kernel void k(device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float *out [[buffer(2)]], uint i [[thread_position_in_grid]]) {
  float v[24]; for (int j = 0; j < 24; j++) v[j] = a[(i + j) & 63] * b[(i + 3*j) & 63];
  float s = 0; for (int j = 0; j < 24; j++) s += v[j] * v[23 - j]; out[i] = s; }
