"""Mutating-call latency under concurrency (the Kubernetes SLI 'API call latency', mutating calls).
usage: load.py kube|ours <concurrency> <total>"""
import http.client, json, ssl, sys, threading, time, uuid, statistics
which, C, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
lat, errs, lock = [], [], threading.Lock()
def conn():
    if which == 'kube':
        return http.client.HTTPSConnection('127.0.0.1', 6443, context=ssl._create_unverified_context(), timeout=30)
    return http.client.HTTPConnection('127.0.0.1', 8080, timeout=30)
def call(c, i):
    if which == 'kube':
        body = json.dumps({'metadata': {'generateName': 'load-'}, 'data': {'feed': 'bigbluebus-2026-08-11'}})
        c.request('POST', '/api/v1/namespaces/default/configmaps', body, {'content-type': 'application/json', 'authorization': 'Bearer local-loadtest-token'})
    else:
        body = json.dumps({'feed_url': 'https://files.mobilitydatabase.org/mdb-37/mdb-37-202608110149/mdb-37-202608110149.zip'})
        c.request('POST', '/api/jobs', body, {'content-type': 'application/json', 'idempotency-key': uuid.uuid4().hex, 'x-forwarded-for': f'10.9.{i // 250}.{i % 250}'})
    r = c.getresponse(); r.read(); return r.status
def worker(k):
    c = conn()
    for i in range(k, N, C):
        t = time.perf_counter()
        try:
            s = call(c, i)
        except Exception as e:
            s = type(e).__name__; c = conn()
        d = time.perf_counter() - t
        with lock:
            lat.append(d)
            if s not in (200, 201, 202): errs.append(s)
t0 = time.perf_counter()
th = [threading.Thread(target=worker, args=(k,)) for k in range(C)]
[x.start() for x in th]; [x.join() for x in th]
T = time.perf_counter() - t0
q = sorted(lat); p = lambda f: q[min(len(q) - 1, int(round(f * (len(q) - 1))))] * 1000
print(json.dumps({'target': which, 'concurrency': C, 'requests': N, 'errors': len(errs), 'error_kinds': sorted(set(map(str, errs)))[:5],
                  'duration_s': round(T, 2), 'throughput_rps': round(N / T, 1), 'p50_ms': round(p(.5), 2), 'p95_ms': round(p(.95), 2),
                  'p99_ms': round(p(.99), 2), 'max_ms': round(q[-1] * 1000, 2)}))
