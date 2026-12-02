"""Count words (whitespace split, everything in the file, diagram and links included), diagram boxes,
boxes and invariants linked to an existing code or test file."""
import re, os, sys
p = sys.argv[1]; s = open(p, encoding='utf-8').read(); base = os.path.dirname(p)
print('file:', p); print('words (all text, wc -w method):', len(s.split()))
rows = re.findall(r'^\| (\S+) \| (.*?) \| \[(.*?)\]\((.*?)\) \|$', s, re.M)
boxes = [r for r in rows if not re.fullmatch(r'I\d', r[0])]; inv = [r for r in rows if re.fullmatch(r'I\d', r[0])]
print('diagram boxes listed:', len(boxes), 'linked to an existing file:', sum(os.path.exists(os.path.join(base, r[3])) for r in boxes))
for r in boxes: print('  box', r[0], '->', r[3], os.path.exists(os.path.join(base, r[3])))
print('invariants listed:', len(inv), 'linked to an existing test file:', sum(os.path.exists(os.path.join(base, r[3])) for r in inv))
for r in inv: print('  ', r[0], r[2], '->', r[3])
