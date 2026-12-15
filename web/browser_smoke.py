"""Optional Playwright end-to-end test; never modifies the live knowledge store."""
import argparse
import shutil
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import server


def exercise(browser, base):
    context = browser.new_context(viewport={"width": 1360, "height": 900})
    errors = []
    page = context.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(base)
    expect(page.locator("h1")).to_have_text("用 HashMap 统计词频")
    expect(page.locator("pre.numbered")).to_contain_text("HashMap<String, Int64>")
    expect(page.locator(".codebar").first).to_contain_text("运行测试")
    nav = page.locator("#navigation").bounding_box()
    art = page.locator(".landscape").bounding_box()
    assert art["y"] >= nav["y"] + nav["height"] - 1
    page.locator("#star").click()
    page.locator("#modes").get_by_text("我的收藏").click()
    expect(page.locator("#count")).to_have_text("1")
    page.locator("#modes").get_by_text("全部条目").click()
    expect(page.locator("#next")).to_be_enabled()
    page.locator("#next").click()
    expect(page.locator("#pages")).to_contain_text("2 /")
    page.locator("#prev").click()
    expect(page.locator("#pages")).to_contain_text("1 /")
    page.locator("#filters").click()
    page.locator("#kind").select_option("api-member")
    page.locator("#search").fill("ArrayList reverse")
    expect(page.locator("h1")).to_have_text("ArrayList<T>.reverse")
    page.locator("#crumb button").click()
    expect(page.locator("h1")).to_have_text("ArrayList<T>")
    page.locator(".children").click()
    expect(page.locator("#scope")).to_be_visible()
    page.locator("#scope button").click()
    expect(page.locator("h1")).to_have_text("用 HashMap 统计词频")

    # Another tab holds a stale draft until the first save has committed.
    other = context.new_page()
    other.goto(page.url)
    other.locator("#edit").click()
    other.locator("#summary").fill("第二个窗口的未保存草稿")
    other.locator("#reason").fill("并发检查")

    page.locator("#edit").click()
    original = page.locator("#summary").input_value()
    updated = original + " <img src=x onerror=alert(1)> 校对完成"
    page.locator("#summary").fill(updated)
    page.locator("#reason").fill("补充说明")
    page.locator("#preview").click()
    expect(page.locator(".lead")).to_have_text(updated)
    expect(page.locator("article img")).to_have_count(0)
    page.locator("#save").click()
    expect(page.locator(".added")).to_contain_text("校对完成")
    page.get_by_role("button", name="确认保存").click()
    expect(page.locator("#editing")).to_be_hidden()
    expect(page.locator(".lead")).to_have_text(updated)

    other.locator("#save").click()
    expect(other.locator("#conflict")).to_be_visible()
    expect(other.locator("#summary")).to_have_value("第二个窗口的未保存草稿")
    other.reload()
    expect(other.locator(".draft-note")).to_contain_text("内容已变化")
    expect(other.get_by_role("button", name="继续编辑")).to_have_count(0)
    other.close()

    page.reload()
    expect(page.locator(".lead")).to_have_text(updated)
    page.locator("#history").click()
    page.locator(".record").first.click()
    page.get_by_role("button", name="载入旧版").click()
    expect(page.locator("#summary")).to_have_value(original)
    page.locator("#save").click()
    page.get_by_role("button", name="确认保存").click()
    expect(page.locator(".lead")).to_have_text(original)
    page.set_viewport_size({"width": 375, "height": 790})
    page.locator("#back").click()
    page.locator("#openNav").click()
    page.locator("#domains").get_by_text("应用示例", exact=True).click()
    page.locator(".row").first.click()
    expect(page.locator("#article")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    context.close()


def exercise_review(browser, base):
    context = browser.new_context(viewport={"width": 1360, "height": 840})
    errors = []
    page = context.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(base)
    page.locator("#trial").click()
    question = page.get_by_role("searchbox", name="试查问题")
    page.get_by_role("button", name="检索报告").click()
    expect(page.locator(".quality")).to_contain_text("预留题")
    expect(page.locator(".quality .warn")).to_be_visible()
    page.set_viewport_size({"width": 375, "height": 790})
    page.get_by_label("筛选待改进查询").select_option("ranking")
    expect(page.locator(".issue").first).to_contain_text("第")
    assert page.locator("#contents").evaluate("e => e.scrollWidth <= e.clientWidth")
    page.locator(".replay").first.click()
    expect(question).not_to_have_value("")
    expect(page.locator(".trial-result .result").first).to_be_visible()
    page.get_by_label("检索策略").select_option("rules")
    question.press("Enter")
    expect(page.locator(".trial-result .result").first).to_be_visible()
    page.get_by_label("检索策略").select_option("hybrid")
    page.set_viewport_size({"width": 1360, "height": 840})
    page.get_by_label("试查范围").select_option("")
    question.fill("ArrayList.add")
    question.press("Enter")
    expect(page.locator(".result").first).to_contain_text("ArrayList<T>.add")
    expect(page.locator(".result").first).to_contain_text("element: T")
    page.get_by_label("检索策略").select_option("baseline")
    expect(page.locator(".result")).to_have_count(0)
    question.press("Enter")
    page.locator(".result").filter(has_text="ArrayList<T>.add").first.click()
    expect(page.locator("h1")).to_have_text("ArrayList<T>.add")
    page.get_by_label("跳转到章节").select_option(index=2)
    page.locator(".jump").click()
    page.locator(".evidence summary").first.click()
    expect(page.locator(".evidence").first).to_contain_text("片段 SHA-256")
    page.locator("#references").click()
    page.get_by_role("button", name="此条目引用").click()
    page.get_by_label("按标题或 ID 筛选引用").fill("arraylist")
    page.locator(".result").first.click()
    expect(page.locator("h1")).to_have_text("ArrayList<T>")

    page.locator("#filters").click()
    page.locator("#review").select_option("quarantined")
    expect(page.locator("#edit")).to_be_disabled()
    expect(page.locator(".meta .isolated")).to_be_visible()
    page.locator("#resetFilters").click()
    expect(page.locator("h1")).to_have_text("用 HashMap 统计词频")
    page.locator("#edit").click()
    page.locator("#summary").fill("未提交的修订")
    page.locator("#reason").fill("核查草稿")
    page.locator("#shelve").click()
    page.reload()
    expect(page.locator(".draft-note")).to_be_visible()
    page.locator("#modes").get_by_text("本页草稿").click()
    expect(page.locator("#count")).to_have_text("1")
    page.get_by_role("button", name="继续编辑").click()
    expect(page.locator("#summary")).to_have_value("未提交的修订")
    expect(page.locator("#reason")).to_have_value("核查草稿")
    page.locator("#body").fill(page.locator("#body").input_value() + "\n~~~text\n<sample>\n~~~~")
    page.locator("#preview").click()
    expect(page.locator(".codebox").last).to_contain_text("<sample>")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#cancel").click()
    expect(page.locator("#count")).to_have_text("0")
    page.goto(base + "/?id=std.ast.class.tokens")
    page.locator(".doc-link").filter(has_text="operator [](index:").first.click()
    expect(page.locator("h1")).to_contain_text("[]")
    page.set_viewport_size({"width": 375, "height": 790})
    page.locator("#trial").click()
    question.fill("ArrayList.add")
    question.press("Enter")
    expect(page.locator(".result").first).to_be_visible()
    assert page.locator("#contents").evaluate("(n) => n.scrollWidth <= n.clientWidth")
    assert not errors, errors
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Use an existing Chromium executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
        snapshot = Path(root) / "browser-test.sqlite3"
        shutil.copyfile(server.DEFAULT_DB, snapshot)
        with server.make_server(snapshot, port=0) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=args.chromium)
                exercise(browser, f"http://127.0.0.1:{http.server_port}/")
                exercise_review(browser, f"http://127.0.0.1:{http.server_port}/")
                browser.close()
            finally:
                http.shutdown()
    print("Browser smoke test passed.")


if __name__ == "__main__":
    main()
