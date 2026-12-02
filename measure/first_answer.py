"""Start a server; poll URL every 50 ms; print seconds to the first HTTP answer of any status, the status and body."""
import subprocess, sys, time, json, urllib.request, urllib.error, os, signal
url, cmd = sys.argv[1], sys.argv[2:]
t = time.perf_counter(); p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
res = None
while time.perf_counter() - t < 120 and p.poll() is None:
    try:
        r = urllib.request.urlopen(url, timeout=2); res = (r.status, r.read()[:300].decode()); break
    except urllib.error.HTTPError as e:
        res = (e.code, e.read()[:300].decode()); break
    except Exception:
        time.sleep(0.05)
dt = time.perf_counter() - t
try: os.killpg(p.pid, signal.SIGKILL)
except ProcessLookupError: pass
err = p.stderr.read()[-400:].decode('utf-8', 'replace')
print(json.dumps({'seconds_to_first_answer': round(dt, 2) if res else None, 'status': res[0] if res else None, 'body': res[1] if res else None,
                  'process_exited': p.returncode if not res else None, 'stderr_tail': err if not res else ''}))
