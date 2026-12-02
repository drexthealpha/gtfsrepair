"""Send a fixed set of failing requests to an API base; check each reply against the one documented error shape
{"error": {"code": <int equal to HTTP status>, "message": <non-empty string>}} and list rate-limit headers."""
import json, sys, urllib.request, urllib.error, time
base = sys.argv[1].rstrip('/')
OURS = len(sys.argv) > 2 and sys.argv[2] == 'ours'
CASES = [
    ('no key, valid body', 'POST', '/api/v1/chat/completions', {'content-type': 'application/json'}, b'{"model":"openai/gpt-4o-mini","messages":[{"role":"user","content":"hi"}]}'),
    ('no key, body not JSON', 'POST', '/api/v1/chat/completions', {'content-type': 'application/json'}, b'{"model":'),
    ('no key, empty body', 'POST', '/api/v1/chat/completions', {'content-type': 'application/json'}, b''),
    ('bad key format', 'POST', '/api/v1/chat/completions', {'content-type': 'application/json', 'authorization': 'Bearer not-a-real-key'}, b'{"model":"openai/gpt-4o-mini","messages":[]}'),
    ('key status, no key', 'GET', '/api/v1/key', {}, None),
    ('unknown route', 'GET', '/api/v1/does-not-exist', {}, None),
    ('wrong method', 'GET', '/api/v1/chat/completions', {}, None),
    ('unknown model, no key', 'POST', '/api/v1/chat/completions', {'content-type': 'application/json'}, b'{"model":"no/such-model","messages":[{"role":"user","content":"hi"}]}'),
]
if OURS:
    J = {'content-type': 'application/json'}
    CASES = [
        ('no Idempotency-Key, valid body', 'POST', '/api/jobs', J, b'{"feed_url":"https://files.mobilitydatabase.org/mdb-37/mdb-37-202608110149/mdb-37-202608110149.zip"}'),
        ('body not JSON', 'POST', '/api/jobs', {**J, 'idempotency-key': 'p1'}, b'{"feed_url":'),
        ('empty body', 'POST', '/api/jobs', {**J, 'idempotency-key': 'p2'}, b''),
        ('field of wrong type', 'POST', '/api/jobs', {**J, 'idempotency-key': 'p3'}, b'{"feed_url": 5}'),
        ('job status, unknown id', 'GET', '/api/jobs/j_unknown', {}, None),
        ('unknown route', 'GET', '/api/does-not-exist', {}, None),
        ('wrong method', 'GET', '/api/jobs', {}, None),
        ('feed on a private address', 'POST', '/api/jobs', {**J, 'idempotency-key': 'p4'}, b'{"feed_url":"http://10.0.0.1/feed.zip"}'),
    ]
ok = nxt = 0
for name, m, path, h, body in CASES:
    req = urllib.request.Request(base + path, data=body, method=m, headers={'user-agent': 'shape-probe/1', **h})
    t = time.perf_counter()
    try:
        r = urllib.request.urlopen(req, timeout=30); st, raw, hd = r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        st, raw, hd = e.code, e.read(), dict(e.headers)
    try:
        j = json.loads(raw); e = j.get('error') if isinstance(j, dict) else None
        shape = isinstance(e, dict) and e.get('code') == st and isinstance(e.get('message'), str) and bool(e.get('message'))
    except Exception:
        shape = False
    ok += shape
    try: nxt += bool(json.loads(raw)['error'].get('metadata', {}).get('next_step'))
    except Exception: pass
    rl = {k: v for k, v in hd.items() if k.lower().startswith('x-ratelimit')}
    print(json.dumps({'case': name, 'method': m, 'path': path, 'status': st, 'matches_shape': shape, 'ratelimit_headers': rl,
                      'ms': round((time.perf_counter() - t) * 1000), 'body': raw[:300].decode('utf-8', 'replace')}))
print(json.dumps({'cases': len(CASES), 'matching_one_error_shape': ok, 'with_a_next_step_field': nxt}))
