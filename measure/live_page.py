"""BEAT-rev7 rows 8, 18 and 21 on the live app, in headless Chromium (Playwright).

time: seconds from opening the page to the first output (the errors before) and to the verdict
      (the errors after), on the Big Blue Bus demo; 3 runs, each in a fresh context.
walk: one uncut recording at 1x of the three demo feeds, each to its verdict.
demo: one uncut recording at 1x of one feed (Big Blue Bus) from the click to its verdict.
usage: live_page.py <url> time|walk|demo <out folder>
"""
import json, subprocess, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

url, mode, out = sys.argv[1].rstrip("/") + "/", sys.argv[2], Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
DEMOS = {"walk": ["Lons", "Big Blue Bus", "Dk Bus"], "demo": ["Big Blue Bus"]}


def pass_notice(browser):
    """A Codespaces port shows GitHub's notice page once per session; pass it, keep its cookie."""
    context = browser.new_context()
    page = context.new_page()
    page.goto(url, wait_until="domcontentloaded")
    print(json.dumps({"notice_title": page.title(), "notice_url": page.url}), file=sys.stderr)
    notice = page.get_by_role("button", name="Continue")
    if notice.count():
        notice.first.click()
        page.wait_for_load_state("networkidle")
    page.screenshot(path=str(out / "after-notice.png"))
    print(json.dumps({"after_title": page.title(), "after_url": page.url,
                      "cookies": [c["name"] for c in context.cookies()],
                      "text": page.inner_text("body")[:300]}), file=sys.stderr)
    state = context.storage_state()
    context.close()
    return state


def text(page, selector):
    return page.eval_on_selector(selector, "e => e.textContent.trim()")


def one(page, label, started):
    page.get_by_role("button", name=label).first.click()
    page.wait_for_function("() => { const b = document.querySelector('#before'); return b && b.textContent.trim() && b.textContent.trim() !== '…'; }", timeout=600000)
    first = time.perf_counter() - started
    page.wait_for_function("() => { const a = document.querySelector('#after'); return a && a.textContent.trim() && a.textContent.trim() !== '…'; }", timeout=600000)
    verdict = time.perf_counter() - started
    return {"feed": label, "first_output_s": round(first, 2), "verdict_s": round(verdict, 2),
            "before": text(page, "#before"), "after": text(page, "#after"), "trips": text(page, "#trips"),
            "footer": text(page, "footer")[:160]}


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    state = pass_notice(browser)
    if mode == "time":
        for run in range(1, 4):
            context = browser.new_context(storage_state=state)
            page = context.new_page()
            started = time.perf_counter()
            page.goto(url, wait_until="domcontentloaded")
            page.get_by_role("button", name="Big Blue Bus").first.wait_for(state="visible")
            ready = round(time.perf_counter() - started, 2)
            row = one(page, "Big Blue Bus", started) | {"run": run, "page_ready_s": ready}
            print(json.dumps(row), flush=True)
            context.close()
    else:
        context = browser.new_context(storage_state=state, record_video_dir=str(out), record_video_size={"width": 1280, "height": 720}, viewport={"width": 1280, "height": 720})
        page = context.new_page()
        started = time.perf_counter()
        page.goto(url, wait_until="domcontentloaded")
        rows = []
        for label in DEMOS[mode]:
            page.get_by_role("button", name=label).first.wait_for(state="visible")
            task = time.perf_counter()
            row = one(page, label, task) | {"starts_at_s": round(task - started, 2)}
            rows.append(row)
            print(json.dumps(row), flush=True)
            page.wait_for_timeout(1500)
            if label != DEMOS[mode][-1]:
                page.goto(url, wait_until="domcontentloaded")
        video = page.video.path()
        context.close()
        mp4 = out / f"{mode}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)], check=True)
        length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)], capture_output=True, text=True, check=True).stdout)
        print(json.dumps({"mode": mode, "seconds": round(length, 2), "tasks": len(rows), "url": url, "uncut": True, "speed": "1x"}), flush=True)
    browser.close()
