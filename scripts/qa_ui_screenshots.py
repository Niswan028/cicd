"""Visual QA script capturing CaseLens at 1280x720 and 1440x900."""
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:8765"


def main() -> None:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        for vp_name, w, h in [("1280x720", 1280, 720), ("1440x900", 1440, 900)]:
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1.5)
            page = ctx.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(URL, wait_until="networkidle")
            page.wait_for_timeout(400)
            if vp_name == "1280x720":
                page.screenshot(path=str(OUT / "login_1280x720.png"))
            page.get_by_role("button", name="Sign In").click()
            page.wait_for_timeout(900)
            # Overview with Disputed finding
            page.screenshot(path=str(OUT / f"overview_{vp_name}.png"))
            # Click first citation to open right Evidence Inspector
            cit = page.locator("button:has-text('bank_export_1_hdfc.csv')").first
            if cit.count() > 0:
                cit.click()
                page.wait_for_timeout(500)
                page.screenshot(path=str(OUT / f"overview_inspector_{vp_name}.png"))
            if vp_name == "1440x900":
                # Evidence tab
                page.get_by_role("button", name="Evidence", exact=True).click()
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / "evidence_1440x900.png"))
                # Timeline tab
                page.get_by_role("button", name="Timeline", exact=True).click()
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / "timeline_1440x900.png"))
                # Chat tab
                page.get_by_role("button", name="Chat", exact=True).click()
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / "chat_1440x900.png"))
            print(f"{vp_name}: console_errors={len(errors)}", errors[:3])
            ctx.close()
        b.close()
    print("Saved QA screenshots to", OUT)


if __name__ == "__main__":
    main()
