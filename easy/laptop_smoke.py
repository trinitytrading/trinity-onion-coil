import sys, os
os.environ['TRINITY_EASY_NOTASK'] = '1'
sys.path.insert(0, '.')
import easy_gui as G
A = 'GKQivhg1PX7a5TVC2bQ7KW1W1u1Ssvm1E7kkwrQJmYgW'
lines = []
rc, out = G.stream_cmd(G.setup_args(A, True), lines.append)
rows, fm = G.parse_setup_output(out)
print('rc', rc)
for r in G.friendly_rows(rows): print(r)
print('fail:', fm)
p = G.latest_summary(); print('price', p.get('price'), 'mode', p.get('mode'))
print('live_on', G.live_on(), 'key', G.key_exists(), 'watching(OnionRunner task)', G.is_watching(), 'task', G.TASK)
print('args', [a for a in G.setup_args(A, True) if a.startswith('--')])
