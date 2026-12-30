"""Run with python -m tests.browser after installing Playwright, Chromium and axe-core."""

import os
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from research.app import create_app
from research.archive import Archive
from research.service import Service
from tests.test_models import SESSION, company
from tests.test_service import MONDAY


def inspect(page, label):
    result = page.evaluate(
        """async () => (await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}})).violations.map(v=>[v.id,v.nodes.slice(0,4).map(n=>[n.target,n.failureSummary])])"""
    )
    if result:
        print(label, result, flush=True)
    return result


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        db = Archive(Path(tmp) / "market.sqlite3")
        db.publish(
            [
                company(symbol="FIX", cap=10e9, margin=0.1),
                company(symbol="XYZ", name="Other", cik="100", cap=1e9, price=80),
            ],
            SESSION,
            MONDAY,
        )
        app = create_app(Service(db, scheduled=False))
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.1)
        port = server.servers[0].sockets[0].getsockname()[1]
        browser = pw.chromium.launch(executable_path=os.getenv("BROWSER_BIN"))
        page = browser.new_page(viewport={"width": 1360, "height": 920})
        page.set_default_timeout(9000)
        page.add_init_script(path=os.getenv("AXE_PATH", "node_modules/axe-core/axe.min.js"))
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{port}", wait_until="networkidle")
        loc = page.locator

        def click(selector):
            loc(selector).first.click()

        def fill(name, value):
            loc(f'#drawer [name="{name}"]').first.fill(value)

        def close():
            page.keyboard.press("Escape")

        def snap(label):
            path = os.getenv("SCREENSHOTS")
            if path:
                page.screenshot(path=str(Path(path) / (label + ".png")))

        def consent():
            loc("#acknowledge").check()
            click("[data-consent=no]")
            expect(loc("#welcome")).not_to_be_visible()

        findings = inspect(page, "welcome")
        consent()
        expect(loc("h1")).to_have_text("Securities Analysis")
        expect(loc("#account")).to_have_text("Sign in")
        expect(loc("#grid tbody tr")).to_have_count(2)
        for theme in ("light", "dark"):
            loc("#theme").select_option(theme)
            for w in (1360, 390):
                page.set_viewport_size({"width": w, "height": 900})
                assert page.evaluate("document.body.scrollWidth") <= w
                snap(theme + str(w))
                findings += inspect(page, theme + str(w))
        page.reload(wait_until="networkidle")
        expect(loc("#theme")).to_have_value("dark")
        loc("#theme").select_option("system")
        page.emulate_media(color_scheme="dark")
        assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"
        loc("#configure").focus()
        page.keyboard.press("Enter")
        expect(loc("#years")).to_be_focused()
        findings += inspect(page, "settings")
        loc("#years").fill("8")
        loc("#return").fill("11.5")
        loc("#margin").fill("30")
        click("#recalculate")
        expect(loc("#assumptions")).to_contain_text("8 yr")
        click("#restore")
        expect(loc("#restore")).not_to_be_visible()
        click("#advanced summary")
        loc("#filters [name=cap]").fill("5")
        expect(loc("#grid tbody tr")).to_have_count(1)
        click("#advanced [data-reset]")
        click("[data-view=compare]")
        expect(loc("#comparison")).to_contain_text("XYZ")
        close()
        page.set_viewport_size({"width": 1360, "height": 900})
        click(".ticker button[data-open]")
        click('#content details:has-text("discounted cash flow") summary')
        expect(loc("#sensitivity-results")).to_contain_text("Central estimate")
        loc("#sensitivity input").last.fill("12")
        expect(loc("#sensitivity-results")).to_contain_text("exceed")
        close()
        click("#account")
        click("[data-view=register]")
        fill("name", "Test User")
        fill("email", "user@example.org")
        fill("password", "A test password 1234")
        click("form[data-tool=register] button")
        expect(loc("form[data-tool=verify]")).to_be_visible()
        with app.state.vault.tx() as t:
            code = t.items("mail")[0][2]["body"].split("\n\n")[1]
        fill("token", code)
        click("form[data-tool=verify] button")
        fill("email", "user@example.org")
        fill("password", "A test password 1234")
        click("form[data-tool=login] button")
        consent()
        expect(loc("#account")).to_contain_text("Test User")
        expect(loc(".avatar")).to_have_text("TU")
        click("#account")
        findings += inspect(page, "profile")
        close()
        click(".ticker .star")
        expect(loc("#saved-count")).to_have_text("1")
        click("[data-view=journal]")
        fill("symbol", "FIX")
        fill("hypothesis", "Revenue growth")
        click("[data-tool=journal] button")
        expect(loc("#tool-body")).to_contain_text("Revenue growth")
        close()
        for name in ["watch", "portfolio", "performance", "calendar", "inbox", "help", "privacy"]:
            click(f".shortcuts [data-view={name}]")
            expect(loc("#tool-body")).not_to_have_text("Loading…")
            assert not loc("#tool-status").inner_text()
            close()
        browser.close()
        server.should_exit = True
        thread.join(timeout=3)
        assert not errors, errors
        assert not findings, "Accessibility violations"
        print("Browser journeys and WCAG automated checks passed.")


if __name__ == "__main__":
    main()
