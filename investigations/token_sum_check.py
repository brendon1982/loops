import json, glob, re

files = sorted(glob.glob('.ralph/*/iter-*.jsonl'))
hits = [p for p in files if '"prompt_tokens"' in open(p, encoding='utf-8', errors='replace').read()]
out = []
for p in hits[:3]:
    out.append('== ' + p)
    for line in open(p, encoding='utf-8'):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        u = e.get('usage')
        if isinstance(u, dict):
            out.append('   %s step=%s %s' % (e.get('event'), e.get('step'), u))
print('\n'.join(out))
