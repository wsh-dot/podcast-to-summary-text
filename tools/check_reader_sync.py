"""Optional live test. Use only two disposable reader accounts on an empty test report."""
import json
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import sync_playwright, expect


def run(url, users, out):
    errors = []
    first, changed, other = (str(uuid4()) for _ in range(3))
    expect.set_options(timeout=35000)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL", "msedge"), headless=True)

        def device(width):
            page = browser.new_page(viewport={"width": width, "height": 840})
            page.set_default_timeout(25000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: dialog.accept())
            response = page.goto(url+"#interview", timeout=50000)
            if url.startswith("https:"):
                assert response.ok
                assert response.body().decode("utf-8").replace("\r\n", "\n") == Path("docs/index.html").read_text(encoding="utf8")
            expect(page.locator("#interview-1")).to_be_visible()
            assert page.locator(".turn").count() == 229
            return page

        def panel(t):
            if not t.locator("#sync").is_visible():
                t.click("#sync-open")

        def close(t):
            t.click("#sync-close")

        def synced(t):
            panel(t)
            expect(t.locator("#sync-state")).to_contain_text("已同步", timeout=65000)
            expect(t.locator("#sync-detail")).to_contain_text("待同步 0")
            close(t)

        def sign_in(t, who=0, merge=False):
            panel(t)
            email, pw = users[who][:2]
            t.fill("#sync-email", email)
            t.fill("#sync-password", pw)
            if merge:
                t.check("#merge-guest")
            t.click("#sync-login button[type=submit]")
            try:
                expect(t.locator("#sync-account")).to_be_visible()
            except AssertionError:
                print("Login:", t.locator("#sync-message").text_content(), flush=True)
                raise
            synced(t)

        def edit(t, text):
            t.click(".tabs [data-mode=notes]")
            t.fill("#note", text)
            t.click(".tabs [data-mode=copy]")

        def download(t):
            panel(t)
            with t.expect_download() as event:
                t.click("#sync-export")
            data = json.loads(event.value.path().read_text(encoding="utf8"))
            assert set(data) == {"format", "report", "items"}
            assert all(set(v) == {"value", "field", "other"} for v in data["items"])
            assert users[0][0] not in json.dumps(data)
            close(t)
            return data

        def restore(t, data):
            panel(t)
            t.set_input_files("#sync-file", {"name": "backup.json", "mimeType": "application/json",
                                             "buffer": json.dumps(data).encode()})

        a, b = device(1366), device(375)
        panel(b)
        b.screenshot(path=out/"mobile-sync.png")
        assert b.evaluate("document.documentElement.scrollWidth<=innerWidth")
        close(b)
        a.click("#interview-1 .mark")
        edit(a, first)
        backup = download(a)
        assert len(backup["items"]) == 2
        restore(b, dict(backup, report="f"*24))
        expect(b.locator("#sync-message")).to_contain_text("无法恢复")
        close(b)
        restore(b, backup)
        expect(b.locator("#sync-message")).to_contain_text("已合并")
        close(b)
        expect(b.locator("#note")).to_have_value(first)
        print("Guest JSON roundtrip and wrong-report rejection OK", flush=True)
        sign_in(a, merge=True)
        print("A uploaded", flush=True)
        sign_in(b)
        expect(b.locator("#note")).to_have_value(first)
        expect(b.locator("#interview-1 .mark")).to_have_attribute("aria-pressed", "true")
        b.context.set_offline(True)
        b.click("#interview-1 .mark")
        edit(b, other)
        if url.startswith("file:"):
            b.reload()
            expect(b.locator("#note")).to_have_value(other)
        edit(a, changed)
        synced(a)
        b.context.set_offline(False)
        panel(b)
        expect(b.locator("#sync-conflicts")).to_contain_text(changed)
        expect(b.locator("#sync-conflicts")).to_contain_text(other)
        b.screenshot(path=out/"conflict.png")
        b.click("#sync-conflicts .primary")
        synced(b)
        # The other device should pick up the merge through polling without a click.
        expect(a.locator("#note")).to_have_value(other+"\n\n"+changed, timeout=75000)
        synced(a)
        expect(a.locator("#interview-1 .mark")).to_have_attribute("aria-pressed","false")
        print("Offline edits, conflict resolution, bookmark removal OK",flush=True)
        # Force the next sync to renew the test session. Do not return or log tokens.
        a.evaluate("""() => {
            const k=Object.keys(localStorage).find(k=>k.endsWith(':session') && k.startsWith('slices-v1:'))
            const session=JSON.parse(localStorage[k])
            session.expires=0
            localStorage[k]=JSON.stringify(session)
        }""")
        panel(a)
        a.uncheck("#sync-auto")
        close(a)
        edit(a, "")
        panel(a)
        expect(a.locator("#sync-state")).to_contain_text("已暂停")
        with a.expect_response(lambda r: "grant_type=refresh_token" in r.url) as renewal:
            a.check("#sync-auto")
        assert renewal.value.ok
        synced(a)
        panel(b)
        b.click("#sync-now")
        expect(b.locator("#note")).to_have_value("")
        synced(b)
        panel(b)
        b.click("#sync-out")
        close(b)
        expect(b.locator("#note")).to_have_value(first)
        sign_in(b,1)
        expect(b.locator("#note")).to_have_value("")
        edit(b, "isolated")
        synced(b)
        panel(a)
        a.click("#sync-now")
        synced(a)
        expect(a.locator("#note")).to_have_value("")
        assert not errors, errors
        print("Deletion, account switch, pause/resume and isolation OK", flush=True)
        browser.close()


if __name__ == "__main__":
    run(os.getenv("READER_URL", Path("docs/index.html").resolve().as_uri()),
        json.loads(os.environ["READER_TEST_USERS"]), Path(os.environ["QA_DIR"]))
