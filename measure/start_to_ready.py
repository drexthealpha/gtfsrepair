"""Start a server process; poll GET <url> every 50 ms; print seconds until HTTP 200, the body, then stop it."""
import subprocess, sys, time, json, urllib.request, os, signal
url, cmd = sys.argv[1], sys.argv[2:]
t = time.perf_counter()
p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
status, body = None, ''
while time.perf_counter() - t < float(os.environ.get('START_TIMEOUT', '180')):
    try:
        r = urllib.request.urlopen(url, timeout=2); status, body = r.status, r.read()[:400].decode()
        if status == 200: break
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()[:400].decode()
    except Exception:
        pass
    if p.poll() is not None: break
    time.sleep(0.05)
dt = time.perf_counter() - t

try: os.killpg(p.pid, signal.SIGKILL)
except ProcessLookupError: pass
err = p.stderr.read()[-300:].decode('utf-8', 'replace')
print(json.dumps({'url': url, 'seconds_to_first_200': round(dt, 2) if status == 200 else None, 'last_status': status, 'body': body, 'exit_early': p.returncode if status != 200 else None, 'stderr_tail': err if status != 200 else ''}))
