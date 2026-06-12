#!/data/data/com.termux/files/usr/bin/bash

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/reports/analysis_packet.md"

cat "$ROOT/prompts/quant_desk_v4.md" > "$OUT"
echo "" >> "$OUT"
echo "---" >> "$OUT"
echo "# MARKET INPUT" >> "$OUT"
cat "$ROOT/input/current_market.md" >> "$OUT"

echo "Built analysis packet:"
echo "$OUT"
