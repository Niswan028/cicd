"""Verify offline Case Queue, Ollama provider routing, and 1280x720 / 1440x900 UI."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        h = c.get("/api/health").json()
        assert h["runtime_mode"] == "offline" and h["chat_provider"] == "ollama" and h["groq_configured"] is False
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        q = c.get("/api/cases/queue?limit=25", headers=hdr).json()
        assert len(q["items"]) >= 2
        alpha = next(x for x in q["items"] if (x.get("display_ref") or x["crime_number"]).startswith("SYN-2026-001"))
        gamma = next(x for x in q["items"] if (x.get("display_ref") or x["crime_number"]).startswith("SYN-2026-003"))
        c.post(f"/api/cases/{alpha['id']}/demo/reset", headers=hdr).raise_for_status()
        c.post(f"/api/cases/{gamma['id']}/demo/reset", headers=hdr).raise_for_status()
        ch = c.post(f"/api/cases/{alpha['id']}/chat", json={"message": "Was the payment after the call?", "use_llm": True}, headers=hdr).json()
        assert ch["provider_used"] in ("ollama", "fallback") and ch["runtime_mode"] == "offline"
        assert "UPI987654321001" in ch["content"] and "10:04 AM" in ch["content"]
        print("HEALTH:", json.dumps({"build_id": h["build_id"], "runtime_mode": h["runtime_mode"], "chat_provider": h["chat_provider"]}))
        print("OFFLINE_CHAT:", json.dumps({"provider_used": ch["provider_used"], "selection_mode": ch["selection_mode"], "fb": ch["fallback_reason"]}))

    errs: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        pg = ctx.new_page()
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(BASE, wait_until="networkidle")
        pg.get_by_role("button", name="Sign In").click()
        pg.wait_for_selector("text=Review the Sequence", timeout=15000)
        pg.get_by_role("button", name="Case Queue").click()
        pg.wait_for_selector("text=Server-side filtered queue", timeout=10000)
        pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / "v2_queue_1280x720.png"))

        pg.locator("main button", has_text="SYN-2026-001").first.click()
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_selector("text=Review the Sequence", timeout=10000)
        pg.wait_for_timeout(600)
        # Inspector must start collapsed!
        assert pg.locator("aside[aria-label='Evidence Inspector']").count() == 0
        pg.locator("button", has_text="10:04 AM").first.click()
        pg.wait_for_selector("aside[aria-label='Evidence Inspector']", timeout=8000)
        pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / "v2_review_1440x900.png"))
        b.close()
    print("CONSOLE_ERRORS:", errs)


if __name__ == "__main__":
    main()
