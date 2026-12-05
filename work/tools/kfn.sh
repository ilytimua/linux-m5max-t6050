#!/bin/sh
# Print one function of the AGXG17X disassembly (work/kc/dis/AGXG17X.txt, not in git) by symbol substring.
# Make it with: llvm-objdump -d --no-show-raw-insn work/kc/kexts/com.apple.AGXG17X > work/kc/dis/AGXG17X.txt
D="$(cd "$(dirname "$0")/.." && pwd)/kc/dis/AGXG17X.txt"
awk -v pat="$1" '
/^fffffe.* <.*>:$/ { p = (index($0, pat) > 0); if (p) print; next }
p && NF { sub(/^fffffe00/, ""); print }
' "$D"
