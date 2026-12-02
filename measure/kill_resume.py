"""Start a pipeline, SIGKILL it 0.1 s after chunk T is logged, resume it; report chunk runs repeated and resume seconds."""
import subprocess, sys, time, os, signal, json, shutil, tempfile
which, T, py = sys.argv[1], float(sys.argv[2]), sys.argv[3]
here = os.path.dirname(os.path.abspath(__file__))
d = tempfile.mkdtemp(); log = os.path.join(d, 'log.txt')
if which == 'langgraph':
    cmd = lambda m: [py, os.path.join(here, 'lg_pipeline.py'), os.path.join(d, 'cp.sqlite'), m, log]
else:
    cmd = lambda m: [py, os.path.join(here, 'ours_pipeline.py'), os.path.join(d, 'store'), m, log]
t0 = time.perf_counter(); p = subprocess.Popen(cmd('start'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
while not (os.path.exists(log) and len(open(log).read().splitlines()) >= int(T)): time.sleep(0.01)
time.sleep(0.1); os.kill(p.pid, signal.SIGKILL); p.wait()
t1 = time.perf_counter(); r = subprocess.run(cmd('resume'), capture_output=True, text=True); t2 = time.perf_counter()
lines = open(log).read().split()
runs = [tuple(l.split()) for l in open(log).read().splitlines()]
first = {(a, b) for m, a, b in runs if m == 'start'}
second = [(a, b) for m, a, b in runs if m == 'resume']
rep = [x for x in second if x in first]
print(json.dumps({'system': which, 'killed_after_chunk_lines': int(T), 'kill_rule': 'SIGKILL 0.1 s after the log shows this many chunks (mid-chunk of node 2)', 'chunks_done_before_kill': len(first), 'chunks_run_on_resume': len(second),
                  'chunks_repeated': len(rep), 'work_repeated_s': round(0.2 * len(rep), 2), 'resume_wall_s': round(t2 - t1, 2),
                  'all_50_chunks_done': len(first | set(second)) == 50, 'resume_exit': r.returncode, 'stderr_tail': r.stderr[-300:]}))
