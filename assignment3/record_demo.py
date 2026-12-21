"""Record the K10 SkillPath Assignment 3 backup demo from a temporary local profile.

Install the Python packages playwright and imageio-ffmpeg in a virtual
environment, install Google Chrome, and run python -m playwright install ffmpeg.
From the repository root run python -B assignment3/record_demo.py. The optional
--chrome argument selects a custom Google Chrome executable.
"""
import argparse
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from imageio_ffmpeg import get_ffmpeg_exe
from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "design"))

from demo_server import DemoApp, DemoServer

WIDTH = 1600
HEIGHT = 900
START = datetime.fromisoformat("2026-12-07T19:05:00+08:00")


@contextmanager
def local_demo(directory):
    clock = [START]
    with DemoServer(("127.0.0.1", 0),
                    DemoApp(directory / "demo.sqlite3", clock=lambda: clock[0], phase3_poc=True)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", clock
        finally:
            server.shutdown()
            thread.join()


def caption(page, section, text, milliseconds=0):
    page.evaluate(
        """([section, text]) => {
            let note = document.getElementById('demo-caption');
            if (!note) {
                note = document.createElement('aside');
                note.id = 'demo-caption';
                note.setAttribute('aria-hidden', 'true');
                Object.assign(note.style, {
                    position: 'fixed', zIndex: '2147483647', bottom: '18px', left: '50%',
                    transform: 'translateX(-50%)', width: 'min(780px, calc(100vw - 48px))',
                    boxSizing: 'border-box', padding: '13px 20px 15px', borderRadius: '12px',
                    pointerEvents: 'none', color: '#fff', background: '#152439',
                    border: '1px solid #7589a4', boxShadow: '0 5px 20px #10243b38',
                    fontFamily: '"Microsoft YaHei UI", "Noto Sans CJK SC", system-ui, sans-serif',
                    fontSize: '20px', lineHeight: '1.45', textAlign: 'left',
                });
                const heading = document.createElement('div');
                Object.assign(heading.style, {
                    color: '#9cd7fa', fontWeight: '700', fontSize: '14px', marginBottom: '4px',
                });
                note.append(heading, document.createElement('div'));
                document.body.append(note);
            }
            note.children[0].textContent = '第 33 小组 SkillPath  ·  ' + section;
            note.children[1].textContent = text;
        }""",
        [section, text],
    )
    if milliseconds:
        page.wait_for_timeout(milliseconds)


def answer(page, values):
    inputs = page.locator("form[data-form=submit-quiz] input[type=text]")
    expect(inputs).to_have_count(len(values))
    for box, value in zip(inputs.all(), values, strict=True):
        box.fill(value)
        page.wait_for_timeout(350)
    submit = page.get_by_role("button", name="提交作答")
    submit.scroll_into_view_if_needed()
    page.wait_for_timeout(800)
    submit.click()


def open_quiz(page, form, *, practice=False):
    label = "开始针对性练习" if practice else "开始测验"
    page.locator("form[data-form=issue-quiz]").get_by_role("button", name=label).click()
    expect(page.locator("form[data-form=submit-quiz]")).to_contain_text(form)


def go_to_report(page, expected):
    page.get_by_role("link", name="查看月报").click()
    topic = page.locator(".formal-topic").filter(has_text="K10")
    expect(topic).to_contain_text(expected)
    topic.evaluate("element => element.scrollIntoView({block: 'center'})")
    return topic


def walk(page, base, clock, evidence_screenshot):
    page.goto(base, wait_until="domcontentloaded")
    study = page.locator("li.task").filter(has_text="学习 · range边界")
    study.get_by_role("button", name="开始", exact=True).wait_for()
    caption(page, "本地合成演示", "D0 完成 K10 学习，从当天的计划任务进入正式即时测验。", 3000)
    study.get_by_role("button", name="开始", exact=True).click()
    study.get_by_role("button", name="完成", exact=True).click()
    expect(study).to_contain_text("已完成")
    page.wait_for_timeout(500)
    quiz = page.locator("li.task").filter(has_text="测验 · range边界")
    quiz.get_by_role("button", name="开始测验").click()
    open_quiz(page, "K10-I@v1")
    caption(page, "D0 · 即时测验", "K10-I@v1 有三道停止边界题。作答后显示本批结果。", 1700)
    answer(page, ["2, 3, 4, 5", "8, 6, 4", "[]"])
    expect(page.locator(".result-score")).to_have_text("3 / 3")
    caption(page, "D0 · 即时 3/3", "三个即时首答均正确。月报仍会等待跨日的新题证据。", 3900)
    topic = go_to_report(page, "尚无正式延迟证据")
    caption(page, "D0 · 月报", "此时只有即时证据，延迟组 0 题。", 3100)

    clock[0] += timedelta(hours=48)
    page.reload(wait_until="domcontentloaded")
    due = topic.get_by_role("button", name="开始到期复测")
    due.wait_for()
    topic.evaluate("element => element.scrollIntoView({block: 'center'})")
    caption(page, "D+2 · 到期复测", "演示时钟向前拨 48 小时。进入 K10 到期复测。", 3100)
    due.click()
    open_quiz(page, "K10-D@v1")
    caption(page, "D+2 · K10-D@v1", "本档案首次收到同目标变式。前两答刻意把停止值算入。", 2300)
    answer(page, ["4, 5, 6, 7, 8", "9, 6, 3, 0", "[]"])
    expect(page.locator(".result-score")).to_have_text("1 / 3")
    expect(page.get_by_text("本档案此前未发过", exact=False)).to_be_visible()
    caption(page, "D+2 · 延迟 1/3", "两道题错在停止值。进入月报追溯这次交卷的原答。", 3800)

    topic = go_to_report(page, "掌握度 66.7% · 4 / 6 题")
    delayed = topic.locator("details").filter(has_text="查看延迟保持原作答")
    delayed.locator("summary").click()
    expect(delayed.get_by_text("K10-D01 · v1", exact=False)).to_be_visible()
    expect(delayed.get_by_text("4, 5, 6, 7, 8", exact=True)).to_be_visible()
    expect(delayed.get_by_text("把停止值算进结果", exact=True)).to_have_count(2)
    practice = topic.get_by_role("button", name="练习停止边界")
    delayed.evaluate("element => element.scrollIntoView({block: 'center'})")
    if evidence_screenshot:
        evidence_screenshot.parent.mkdir(parents=True, exist_ok=True)
        page.wait_for_function("getComputedStyle(document.querySelector('#toast')).opacity === '0'")
        page.locator("#demo-caption").evaluate("element => element.style.visibility = 'hidden'")
        delayed.screenshot(path=str(evidence_screenshot))
        page.locator("#demo-caption").evaluate("element => element.style.visibility = 'visible'")
    caption(page, "证据追溯 · 首答与错因", "K10-D01 的首答包含停止值 8。报告可直接打开停止边界练习。", 5100)
    practice.click()
    expect(page.locator("form[data-form=issue-quiz]")).to_contain_text("错因 · 把停止值算进结果")
    open_quiz(page, "K10-P01@v1", practice=True)
    caption(page, "针对性练习 · K10-P01@v1", "从原错因进入倒序变式，填写不含停止值的结果。", 3100)
    answer(page, ["12, 9, 6"])
    expect(page.locator(".result-score")).to_have_text("1 / 1")
    expect(page.get_by_text("练习记录", exact=False)).to_be_visible()
    caption(page, "练习首答 1/1", "这次成绩记入练习。回到月报核对正式分母。", 3000)
    go_to_report(page, "掌握度 66.7% · 4 / 6 题")
    caption(page, "复核 · 正式依据 4/6", "正式即时 3/3、延迟 1/3。练习后月报仍显示 66.7%。", 6500)


def record(directory, chrome, evidence_screenshot):
    with local_demo(directory) as (base, clock), sync_playwright() as playwright:
        option = {"executable_path": str(chrome)} if chrome else {"channel": "chrome"}
        browser = playwright.chromium.launch(headless=True, **option)
        size = {"width": WIDTH, "height": HEIGHT}
        context = browser.new_context(viewport=size, record_video_dir=directory, record_video_size=size,
                                      locale="zh-CN", timezone_id="Asia/Shanghai", reduced_motion="reduce")
        try:
            context.route("**/*", lambda route: route.continue_()
                          if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            page.set_default_timeout(6000)
            failures = []
            page.on("pageerror", lambda error: failures.append(str(error)))
            walk(page, base, clock, evidence_screenshot)
            if failures:
                raise RuntimeError(f"Browser errors during demo: {failures}")
            video = page.video.path()
        finally:
            context.close()
            browser.close()
        return video


def encode(source, target):
    ffmpeg = get_ffmpeg_exe()
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
        "-an", "-vf", "fps=25", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
    ], check=True)
    probe = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-i", str(target), "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    match = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", probe.stderr)
    if not match or f"{WIDTH}x{HEIGHT}" not in probe.stderr:
        raise RuntimeError("Could not verify the rendered video's duration and dimensions")
    hours, minutes, seconds = map(float, match.groups())
    duration = hours * 3600 + minutes * 60 + seconds
    if not 35 <= duration <= 90:
        raise RuntimeError(f"Unexpected recording duration: {duration:.2f} seconds")
    return duration


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "SkillPath_Assignment3_Demo.mp4")
    parser.add_argument("--chrome", type=Path, help="Use a nonstandard Google Chrome executable")
    parser.add_argument("--evidence-screenshot", type=Path, help="Also capture the expanded delayed answer")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="skillpath-assignment3-") as temp:
        directory = Path(temp)
        source = record(directory, args.chrome, args.evidence_screenshot)
        target = directory / "demo.mp4"
        duration = encode(source, target)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target, args.output)
    print(f"{duration:.2f}s {WIDTH}x{HEIGHT}, {args.output.stat().st_size} bytes: {args.output}")


if __name__ == "__main__":
    main()
