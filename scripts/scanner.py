#!/usr/bin/env python3

print()
print("QUANT DESK SCANNER")
print("------------------")
print()

markets = [
    ("Bitcoin > 120k", 0.42),
    ("ETH ETF Approval", 0.37),
    ("Fed Rate Cut", 0.61)
]

for m,p in markets:
    print(f"{m:25} {p}")
