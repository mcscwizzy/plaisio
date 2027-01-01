from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.playwright.support import (
    isolated_app_server,
    open_home,
    select_passage,
    set_theme,
    wait_for_panel_animations_idle,
)

ROOT = Path(__file__).resolve().parent.parent
AFTER = ROOT / "docs/screenshots/ui-refinement/after"
GUIDE = ROOT / "bhf_web/static/guide"


def seed_personal_study(page):
    page.evaluate(
        """async () => {
          const db = window.BHFOfflineDB;
          const base = Date.now();
          const mk = (offset) => new Date(base - offset).toISOString();
          await db.upsertOfflineNote({
            id: "demo-note-word",
            book: "John",
            chapter: 1,
            start_verse: 1,
            end_verse: 1,
            selected_text: "In the beginning was the Word",
            body: "John opens by grounding the Word before creation. Notice the parallel with Genesis 1 and the light and life language that follows.",
            created_at: mk(400000),
            updated_at: mk(200000),
            canonical_object_ids: [],
          });
          await db.upsertOfflineNote({
            id: "demo-note-hear",
            book: "John",
            chapter: 1,
            start_verse: 14,
            end_verse: 14,
            selected_text: "And the Word was made flesh",
            body: "Highlight — What passage stands out?\\n\\nExplain — The Word takes on flesh and dwells among us.\\n\\nApply — God draws near to ordinary life.\\n\\nRespond — Slow down and worship.",
            created_at: mk(300000),
            updated_at: mk(100000),
            canonical_object_ids: [],
          });
          await db.upsertOfflineNote({
            id: "demo-note-standalone",
            book: null,
            chapter: null,
            start_verse: null,
            end_verse: null,
            selected_text: "",
            body: "Standalone reflection: keep a short journal of what I notice about light and witness this week.",
            created_at: mk(500000),
            updated_at: mk(500000),
            canonical_object_ids: [],
          });
          await db.upsertOfflineHighlight({
            id: "demo-highlight",
            book: "John",
            chapter: 1,
            start_verse: 1,
            end_verse: 1,
            selected_text: "In the beginning was the Word, and the Word was with God",
            color: "yellow",
            created_at: mk(250000),
            updated_at: mk(250000),
          });
          await db.upsertOfflineSavedStudy({
            id: "demo-saved",
            book: "John",
            chapter: 1,
            start_verse: 1,
            end_verse: 1,
            selected_text: "In the beginning was the Word",
            study_type: "passage",
            title: "John 1:1",
            created_at: mk(150000),
            updated_at: mk(150000),
          });
        }"""
    )


def open_my_study(page):
    page.locator('[data-testid="app-dock-notes"]').click()
    page.wait_for_function("() => document.body.dataset.appSection === 'notes'")
    wait_for_panel_animations_idle(page)


def show_all_notes(page):
    nav = page.locator('[data-testid="my-study-nav-notes"]')
    if nav.is_visible():
        nav.click()
    else:
        page.locator('[data-testid="all-notes-button"]').click()
    page.wait_for_selector("#notes-list .note-card")
    wait_for_panel_animations_idle(page)


def capture(page, path: Path, full_page: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=full_page)
    print("captured", path.relative_to(ROOT))


def open_settings(page):
    page.locator('[data-testid="reader-controls-trigger"]').click()
    page.locator("#reader-controls-sheet[open]").wait_for()
    page.wait_for_timeout(200)


def close_settings(page):
    page.locator("[data-reader-controls-close]").click()
    page.locator("#reader-controls-sheet[open]").wait_for(state="detached")


def main():
    AFTER.mkdir(parents=True, exist_ok=True)
    GUIDE.mkdir(parents=True, exist_ok=True)
    errors = []
    with isolated_app_server(prefix="ui-after-", test_mode=True, explorer_enabled=True) as base:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--hide-scrollbars"])
            for width, height, mobile, label in [(1440, 1000, False, "desktop"), (390, 844, True, "mobile")]:
                ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1, is_mobile=mobile)
                page = ctx.new_page()
                page.set_default_timeout(45000)
                page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
                page.on("console", lambda message: errors.append(f"console {message.type}: {message.text}") if message.type == "error" else None)
                open_home(page, base)
                select_passage(page, "John", 1)
                seed_personal_study(page)
                page.reload(wait_until="load")
                page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
                for theme in ("light", "dark"):
                    set_theme(page, theme)
                    page.evaluate(
                        "theme => { if (typeof window.applyTheme === 'function') window.applyTheme(theme, {persist: false}); }",
                        theme,
                    )
                    open_my_study(page)
                    show_all_notes(page)
                    capture(page, AFTER / f"my-study-{label}-{theme}.png")
                    if label == "desktop" and theme == "light":
                        page.locator('[data-testid="my-study-nav-hear"]').click()
                        page.wait_for_selector("#notes-list .note-card[data-note-kind='hear']")
                        capture(page, AFTER / f"my-study-hear-{label}-{theme}.png")
                        page.locator('[data-testid="my-study-nav-highlights"]').click()
                        page.wait_for_selector("#highlights-list .highlight-card")
                        capture(page, AFTER / f"my-study-highlights-{label}-{theme}.png")
                        page.locator('[data-testid="my-study-nav-saved"]').click()
                        page.wait_for_selector("#saved-studies-list .saved-study-card")
                        capture(page, AFTER / f"my-study-saved-{label}-{theme}.png")
                    open_settings(page)
                    capture(page, AFTER / f"settings-{label}-{theme}.png")
                    page.locator(".reader-settings-backup").scroll_into_view_if_needed()
                    page.wait_for_timeout(150)
                    capture(page, AFTER / f"backup-{label}-{theme}.png")
                    close_settings(page)
                    page.locator('[data-testid="app-dock-bible"]').click()
                    page.wait_for_function("() => document.body.dataset.appSection === 'bible'")
                    wait_for_panel_animations_idle(page)
                    open_settings(page)
                    page.locator('[data-testid="settings-user-guide"]').click()
                    page.locator("#plaisio-guide-dialog[open]").wait_for()
                    page.wait_for_timeout(300)
                    capture(page, AFTER / f"guide-{label}-{theme}.png")
                    page.locator("[data-guide-close]").click()
                    page.locator("#plaisio-guide-dialog[open]").wait_for(state="detached")
                    close_settings(page)
                ctx.close()

            # Guide illustrations at a desktop width.
            ctx = browser.new_context(viewport={"width": 1280, "height": 820}, device_scale_factor=1)
            page = ctx.new_page()
            page.set_default_timeout(45000)
            page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            page.on("console", lambda message: errors.append(f"console {message.type}: {message.text}") if message.type == "error" else None)
            open_home(page, base)
            select_passage(page, "John", 1)
            seed_personal_study(page)
            page.reload(wait_until="load")
            page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
            set_theme(page, "light")
            page.locator('[data-testid="app-dock-bible"]').click()
            page.wait_for_timeout(400)
            wait_for_panel_animations_idle(page)
            capture(page, GUIDE / "reading.png")
            page.locator('[data-testid="app-dock-explore"]').click()
            page.wait_for_timeout(1200)
            wait_for_panel_animations_idle(page)
            capture(page, GUIDE / "research.png")
            open_my_study(page)
            show_all_notes(page)
            page.wait_for_timeout(200)
            capture(page, GUIDE / "my-study.png")
            open_settings(page)
            page.locator(".reader-settings-backup").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            page.locator(".reader-settings-backup").screenshot(path=str(GUIDE / "backup.png"))
            print("captured", (GUIDE / "backup.png").relative_to(ROOT))
            close_settings(page)
            # Study Companion view (research or passage overview with panel visible).
            page.locator('[data-testid="app-dock-bible"]').click()
            page.wait_for_timeout(500)
            wait_for_panel_animations_idle(page)
            panel = page.locator("[data-study-companion] .study-companion")
            screenshot_target = panel if panel.count() else page.locator("body")
            screenshot_target.screenshot(path=str(GUIDE / "study-companion.png"))
            print("captured", (GUIDE / "study-companion.png").relative_to(ROOT))
            ctx.close()
            browser.close()
    if errors:
        print("BROWSER ERRORS:")
        for error in errors:
            print(error)
        raise SystemExit(1)
    print("capture complete")


if __name__ == "__main__":
    main()
