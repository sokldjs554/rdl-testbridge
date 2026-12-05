"""Verify the shipped reviewer with real browser workers and exported artifacts."""
import hashlib
import json
import os
from pathlib import Path
import sys
import zipfile

from playwright.sync_api import expect, sync_playwright


def exercise(browser, width, value):
    p = browser.new_page(viewport={"width": width, "height": 900})
    errors = []
    p.on("pageerror", lambda exc: errors.append(str(exc)))
    p.goto(sys.argv[1], wait_until="domcontentloaded")
    expect(p.locator("#approve")).to_be_enabled(timeout=90000)
    expect(p.locator("#entity")).to_have_text("axi_dma_reg.block_size")
    expect(p.locator("#scores")).to_contain_text("이전 19/21　신규 21/21")
    expect(p.locator("#run")).to_be_disabled()
    assert p.locator("#rows button").all_text_contents() == ["512", "1024", "2048"]
    p.click("#approve")
    p.click("#run")
    expect(p.locator("#scores")).to_contain_text("현재 · 브라우저 실행", timeout=60000)
    p.get_by_role("button", name=str(value), exact=True).click()
    mobile = width < 790
    if mobile:
        p.click('[data-tab="spec"]')
        expect(p.locator("#rdl")).to_contain_text("Values larger than 64")
        p.click('[data-tab="observations"]')
        expect(p.locator("#selected")).to_contain_text(str(value))
    original_sha = p.locator("#patchsha").get_attribute("title")
    p.click("#add")
    expect(p.locator("#gitdiff .picked")).to_contain_text(f"check_value({hex(value)}, False)")
    expect(p.locator("#state")).to_have_text("미실행 · 재승인 필요")
    expect(p.locator("#run")).to_be_disabled()
    expect(p.locator("#export")).to_be_disabled()
    expect(p.locator("#scores")).to_have_text("이전 패치 실행 결과　이전 19/21　신규 21/21")
    new_sha = p.locator("#patchsha").get_attribute("title")
    assert new_sha != original_sha
    p.click("#approve")
    expect(p.locator("#state")).to_have_text("현재 패치 승인됨 · 실행 대기")
    expect(p.locator("#scores")).to_contain_text("이전 패치 실행 결과")
    p.click("#run")
    expect(p.locator("#scores")).to_contain_text("현재 · 브라우저 실행　이전 19/22　신규 22/22", timeout=60000)
    expect(p.locator("#scores")).to_contain_text("이전 19/21　신규 21/21")
    with p.expect_download() as dl:
        p.click("#export")
    with zipfile.ZipFile(dl.value.path()) as archive:
        plan = json.loads(archive.read("plan.json"))
        receipt = json.loads(archive.read("review.json"))
        assert plan["extra"] == [value]
        assert plan["patch_sha256"] == new_sha == hashlib.sha256(archive.read("tests.patch")).hexdigest()
        assert {e["action"] for e in receipt["events"]} >= {"approve", "supersede", "dry_run", "execute", "finish"}
        assert f"check_value({hex(value)}, False)" in archive.read("tests.patch").decode()
    assert "boundary" in p.locator("#trace").text_content()
    p.select_option("#project", "pll")
    expect(p.locator("#state")).to_have_text("실행 보류", timeout=90000)
    expect(p.locator("#hold")).to_contain_text("쓰기 시점의 pll_locked")
    expect(p.locator("#approve")).to_be_disabled()
    expect(p.locator("#run")).to_be_disabled()
    p.fill("#question", "쓰는 클록의 잠금 신호를 기록할 수 있습니까?")
    with p.expect_download() as dl:
        p.click("#export")
    held = json.loads(dl.value.path().read_text())
    assert held["executed"] is False and held["patch_sha256"] is None and "클록" in held["reviewer_note"]
    p.go_back()
    expect(p.locator("#scores")).to_contain_text("19/22")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    if directory := os.environ.get("REVIEWER_SCREENSHOTS"):
        p.screenshot(path=str(Path(directory) / f"reviewer-{width}.png"))
    p.close()
    print(f"PASS reviewer {width}px, real patch + {value} B, approval reset, two RTL scores, ZIP and PLL hold", flush=True)


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox", "--disable-dev-shm-usage"])
    for size, chosen in ((1440, 512), (390, 1024)):
        exercise(browser, size, chosen)
    browser.close()
