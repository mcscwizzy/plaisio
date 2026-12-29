"""Shared synchronization helpers for GUI browser tests."""

from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait


def wait_for_visible_reader_control(driver, selector: str, timeout: float = 20.0):
    """Return a reader control once it is ready for a native click.

    On mobile, the reader header and toolbar slide with CSS transforms. The
    toolbar reveal takes 180 ms after the hidden body class clears, so waiting
    only for the class can return while the control is still moving and a
    native Selenium click raises ElementNotInteractableException. This helper
    waits for the header/toolbar animation to finish and verifies that the
    target is connected, visible, enabled, fully inside the viewport, and
    unobstructed at its click point.
    """

    def control_is_ready(browser):
        element = browser.find_element(By.CSS_SELECTOR, selector)
        if not element.is_displayed() or not element.is_enabled():
            return False
        return bool(
            browser.execute_script(
                """
                const element = arguments[0];
                if (!element || !element.isConnected) return false;
                if (document.body.classList.contains('reader-mobile-chrome-hidden')) return false;
                if (element.disabled || element.getAttribute('aria-disabled') === 'true') return false;
                if (element.closest('[inert]')) return false;
                const style = getComputedStyle(element);
                if (style.visibility === 'hidden' || style.pointerEvents === 'none') return false;
                const animated = [
                  document.querySelector('[data-reader-toolbar]'),
                  document.querySelector('.reader-page > .header'),
                  element,
                ];
                for (const target of animated) {
                    const animations = target?.getAnimations?.() || [];
                    if (animations.some((animation) => animation.playState === 'running')) {
                        return false;
                    }
                }
                const rect = element.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) return false;
                if (
                  rect.top < 0
                  || rect.left < 0
                  || rect.bottom > window.innerHeight
                  || rect.right > window.innerWidth
                ) return false;
                const hit = document.elementFromPoint(
                  rect.left + rect.width / 2,
                  rect.top + rect.height / 2,
                );
                return Boolean(hit && (hit === element || element.contains(hit)));
                """,
                element,
            )
        )

    wait = WebDriverWait(driver, timeout)
    wait.until(control_is_ready)
    return driver.find_element(By.CSS_SELECTOR, selector)
