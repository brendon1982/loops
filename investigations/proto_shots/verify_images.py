"""Playwright verification for image-bearing prototype messages.

Covers: mock conversation (single-image bubble, two-image bubble,
assistant reply referencing an image), lightbox on thumbnail click,
composer attach -> tray -> send -> bubble + tray cleared, tray removal,
screenshots under two themes, console errors. Usage:
python investigations/proto_shots/verify_images.py
"""
import pathlib
import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8793/prototype"
SHOTS = pathlib.Path(__file__).parent / "images"
SHOTS.mkdir(exist_ok=True)

failures = []
console_errors = []


def check(cond, label):
    if not cond:
        failures.append(label)


def set_theme(page, theme):
    page.eval_on_selector(
        "#prototype-theme-select",
        "(sel, t) => { sel.value = t; sel.dispatchEvent(new Event('change')); }",
        theme)


def open_chat(page, chat_id):
    page.click(f"#prototype-chat-list li[data-chat-id='{chat_id}'] button")
    page.wait_for_timeout(150)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.on("console", lambda m: console_errors.append(m.text)
            if m.type == "error" else None)
    page.on("pageerror", lambda e: console_errors.append(str(e)))
    page.goto(URL)
    page.wait_for_selector("#prototype-theme-select")
    page.wait_for_timeout(200)

    # -- mock conversation with images (chat c2) --
    open_chat(page, "c2")
    bubbles = page.query_selector_all("#prototype-chat-messages .chat-bubble img")
    check(len(bubbles) == 3,
          f"expected 3 in-thread thumbnails, got {len(bubbles)}")
    counts = page.eval_on_selector_all(
        "#prototype-chat-messages .chat",
        "els => els.map(e => e.querySelectorAll('img').length)")
    check(counts[:4] == [1, 0, 2, 0],
          f"expected [1,0,2,0] thumbs per message, got {counts}")
    text = page.inner_text("#prototype-chat-messages")
    check("Looking at your screenshot" in text,
          "assistant reply does not reference the image")

    # assistant reply renders as text, thumbs sit in the user bubbles
    page.screenshot(path=str(SHOTS / "conversation_light.png"), full_page=True)

    # -- lightbox --
    page.click("#prototype-chat-messages .chat-bubble img")
    page.wait_for_timeout(150)
    check(page.is_visible("#prototype-lightbox[open]"), "lightbox did not open")
    src = page.get_attribute("#prototype-lightbox-img", "src")
    check(src and src.startswith("data:image/"), "lightbox src is not a data URI")
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check(not page.is_visible("#prototype-lightbox[open]"),
          "lightbox did not close on Escape")

    # -- composer flow: attach via tray mock shortcut, send, tray clears --
    page.fill("#prototype-chat-input", "One more look at this chart:")
    page.click("#prototype-btn-mock-image")
    page.wait_for_timeout(100)
    tray_imgs = page.query_selector_all("#prototype-attachment-chips img")
    check(len(tray_imgs) == 2, f"tray should hold 2 chips, got {len(tray_imgs)}")
    check(page.is_visible("#prototype-attachment-tray"), "tray not visible")
    page.screenshot(path=str(SHOTS / "tray_light.png"),
                    clip=None)

    page.click("#prototype-chat-send")
    page.wait_for_timeout(150)
    check(len(page.query_selector_all("#prototype-attachment-chips img")) == 0,
          "tray chips not cleared after send")
    last_user = page.query_selector_all("#prototype-chat-messages .chat-bubble-primary")[-1]
    sent_imgs = last_user.query_selector_all("img")
    check(len(sent_imgs) == 2,
          f"sent bubble should carry 2 thumbs, got {len(sent_imgs)}")
    # wait for the simulated stream to finish
    page.wait_for_timeout(4500)

    # -- tray removal --
    page.click("#prototype-btn-mock-image")
    page.wait_for_timeout(100)
    remove = page.query_selector_all("#prototype-attachment-chips button")
    check(len(remove) == 2, f"expected 2 remove buttons, got {len(remove)}")
    remove[0].click()
    page.wait_for_timeout(100)
    check(len(page.query_selector_all("#prototype-attachment-chips img")) == 1,
          "tray removal did not drop a chip")
    # switch chats (tray resets per open), come back
    open_chat(page, "c1")
    check(len(page.query_selector_all("#prototype-attachment-chips img")) == 0,
          "tray chips not cleared on chat switch")

    # -- dark theme pass --
    set_theme(page, "dark")
    open_chat(page, "c2")
    page.wait_for_timeout(100)
    page.screenshot(path=str(SHOTS / "conversation_dark.png"), full_page=True)
    set_theme(page, "light")
    page.screenshot(path=str(SHOTS / "conversation_light2.png"), full_page=True)

    browser.close()

for err in console_errors:
    failures.append(f"console error: {err}")

if failures:
    print("FAIL")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("PASS: image messages, lightbox, composer flow, tray removal, themes")
