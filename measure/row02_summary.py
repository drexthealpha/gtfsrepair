"""BEAT-rev7 row 2: summarize `lizard -l python --csv <folders>` the way 02-world.txt does.

usage: row02_summary.py lizard.csv
"""
import csv, sys, statistics
rows = [r for r in csv.reader(open(sys.argv[1], encoding="utf-8")) if len(r) > 7 and r[1].isdigit()]
ccn = sorted(((int(r[1]), f"{r[7]}@{r[6]}") for r in rows), reverse=True)
over = [c for c in ccn if c[0] > 15]
print(f"functions: {len(ccn)}; CCN>15: {len(over)} ({100 * len(over) / len(ccn):.2f}%); "
      f"CCN>10: {sum(c[0] > 10 for c in ccn)}; max CCN: {ccn[0][0]}; mean CCN: {statistics.mean(c[0] for c in ccn):.2f}")
for value, name in over:
    print(f"  above 15: {value} {name}")
