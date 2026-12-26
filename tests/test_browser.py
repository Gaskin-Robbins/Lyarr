import os
import re
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from conftest import SAMPLE

from lyarr.synth import KokoroSynth, PiperSynth
from lyarr.web import create_app

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


@pytest.fixture(scope="module")
def browser():
    chrome = os.environ.get("LYARR_TEST_CHROME") or next(
        (path for name in ("google-chrome", "chromium", "chromium-browser") if (path := shutil.which(name))), None,
    )
    if not chrome:
        pytest.skip("Chrome or Chromium is required")
    with playwright.sync_playwright() as driver:
        instance = driver.chromium.launch(executable_path=chrome)
        yield instance
        instance.close()


@pytest.fixture
def page(browser, settings, fake_piper):
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        for _ in range(300):
            if server.started:
                break
            time.sleep(0.01)
        assert server.started, "Lyarr server did not start"
        tab = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        try:
            tab.goto(f"http://127.0.0.1:{listener.getsockname()[1]}")
            yield tab
        finally:
            tab.close()
            server.should_exit = True
            worker.join(timeout=5)


def capture(page, name):
    directory = os.environ.get("LYARR_TEST_SCREENSHOTS")
    if directory:
        path = Path(directory)
        path.mkdir(exist_ok=True)
        page.screenshot(path=path / f"{name}.png")


def upload(page, name, data, mime="application/epub+zip"):
    page.locator("#upload").set_input_files({"name": name, "mimeType": mime, "buffer": data})
    expect(page.locator("#upload")).to_have_value("")


@pytest.mark.parametrize("fake_piper", [2], indirect=True)
def test_review_and_compile_in_browser(page, settings):
    library = page.locator("#library")
    expect(library).to_have_text("No EPUB files found.")
    upload(page, "sample-story.epub", SAMPLE.read_bytes())
    expect(library).to_contain_text("Ready for review")
    book = library.get_by_role("button", name=re.compile("^The Lantern at Saltmarsh"))
    search = page.get_by_role("searchbox", name="Search books")
    for query in ("saltmarsh", "Lyarr Samples", "sample-story"):
        search.fill(query)
        expect(book).to_be_visible()
    status_filter = page.get_by_label("Status", exact=True)
    status_filter.select_option("error")
    expect(library).to_have_text("No matching books.")
    page.get_by_role("button", name="Clear filters").click()
    expect(book).to_be_visible()

    rows = page.locator("#cast tr")
    words = rows.locator("td:nth-child(3) .muted").all_text_contents()
    counts = [int(text.split(" · ")[1].split()[0]) for text in words]
    assert counts == sorted(counts, reverse=True) and counts
    assert all(text.endswith(" passages") for text in words)
    voice = page.get_by_label("Voice for Pip")
    voice.select_option("en_US-kathleen-low")
    expect(voice).to_be_enabled()
    page.reload()
    book.click()
    expect(voice).to_have_value("en_US-kathleen-low")
    capture(page, "desktop-cast")

    previews = rows.get_by_role("button")
    previews.nth(0).click()
    expect(previews.nth(0)).to_have_text("■ Stop")
    previews.nth(1).click()
    expect(previews.nth(0)).to_have_text("▶ Preview")
    expect(previews.nth(1)).to_have_text("■ Stop")
    previews.nth(1).click()
    expect(previews.nth(1)).to_have_text("▶ Preview")
    previews.nth(0).click()
    expect(previews.nth(0)).to_have_text("■ Stop")
    expect(previews.nth(0)).to_have_text("▶ Preview", timeout=5000)

    for width in (375, 390):
        page.set_viewport_size({"width": width, "height": 844})
        rows.first.evaluate("row => row.scrollIntoView({block:'start'})")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert rows.evaluate_all("""rows => rows.every(row => {
            const [rank, sample] = row.cells;
            const card = row.getBoundingClientRect();
            const select = row.querySelector('select').getBoundingClientRect();
            return rank.getBoundingClientRect().top === sample.getBoundingClientRect().top
                && select.left >= card.left && select.right <= card.right;
        })""")
        capture(page, f"mobile-cast-{width}")

    for chapter in page.locator("#chapters input").all():
        chapter.uncheck()
    compile_button = page.get_by_role("button", name="Compile audiobook")
    error = page.get_by_role("alert")
    compile_button.click()
    expect(error).to_have_text("Select at least one chapter.")
    expect(error).to_be_in_viewport()
    capture(page, "mobile-chapter-validation")
    page.locator("#chapters input").first.check()
    compile_button.click()
    expect(page.get_by_role("button", name="Cancel")).to_be_in_viewport()
    capture(page, "mobile-compile-progress")
    result = page.locator("#result")
    expect(result.get_by_role("heading", name="Ready for Audiobookshelf")).to_be_in_viewport(timeout=15000)
    capture(page, "mobile-compile-complete")

    metadata = result.get_by_role("link", name="metadata.json")
    with page.expect_download() as download:
        metadata.click()
    assert download.value.suggested_filename == "metadata.json"
    url = page.url
    next(settings.output.rglob("metadata.json")).unlink()
    metadata.click()
    expect(error).to_have_text("File not found")
    assert page.url == url
    next(settings.output.rglob("*.m4b")).unlink()
    page.get_by_role("button", name="Refresh", exact=True).click()
    expect(result.get_by_role("heading", name="Output files missing")).to_be_visible()
    expect(result.get_by_role("link", name=re.compile(r"\.m4b$"))).to_have_count(0)
    expect(metadata).to_have_count(0)
    assert page.url == url
    result.scroll_into_view_if_needed()
    capture(page, "mobile-output-missing")
    page.reload()
    book.click()
    expect(result.get_by_text("Some output files are missing.", exact=False)).to_be_visible()
    expect(metadata).to_have_count(0)


def test_failed_voice_list_does_not_keep_previous_book_controls(page):
    epub = SAMPLE.read_bytes()
    library = page.locator("#library")
    choice = page.get_by_label("Voice for Pip")
    for count, name in enumerate(("first", "second"), 1):
        upload(page, f"{name}.epub", epub)
        expect(library.get_by_text("Uploads · Ready for review", exact=False)).to_have_count(count)
        expect(choice).to_be_visible()

    api = f"{page.url}api"
    projects = {book["name"]: book["id"] for book in page.request.get(f"{api}/library").json()}
    search = page.get_by_role("searchbox", name="Search books")
    open_book = library.locator("button:not(.remove)")
    search.fill("first")
    open_book.click()
    expect(open_book).to_have_class("active")
    expect(choice).to_be_visible()
    old_voice = choice.input_value()

    search.fill("second")
    page.route(re.compile(r"/api/voices\?"), lambda route: route.fulfill(
        status=503, json={"detail": "Voice service unavailable"},
    ), times=1)
    open_book.click()
    expect(page.get_by_role("alert")).to_have_text("Voice service unavailable")
    expect(page.locator("#cast tr")).to_have_count(0)
    expect(page.locator("#chapters li")).to_have_count(0)
    expect(choice).to_have_count(0)

    page.get_by_role("button", name="Refresh", exact=True).click()
    expect(choice).to_be_visible()
    with page.expect_response(f"**/api/projects/{projects['second']}/voices") as saved:
        choice.select_option("en_US-kathleen-low")
    assert saved.value.ok
    assert page.request.get(f"{api}/projects/{projects['first']}").json()["voices"]["Pip"] == old_voice


def test_review_filters_providers_preserving_saved_voices(page, monkeypatch):
    monkeypatch.setattr(KokoroSynth, "speak", PiperSynth.speak)
    upload(page, "mixed.epub", SAMPLE.read_bytes())
    provider = page.get_by_label("TTS provider")
    choice = page.get_by_label("Voice for Pip")
    expect(choice).to_be_visible()
    expect(provider).to_have_value("piper")
    expect(choice.locator('option[value^="kokoro:"]')).to_have_count(0)
    previous = choice.input_value()

    provider.select_option("kokoro")
    expect(choice).to_have_value(previous)
    expect(choice.locator('option[value^="en_"]')).to_have_count(1)
    with page.expect_response("**/api/projects/*/voices") as save:
        choice.select_option("kokoro:bm_george")
    assert save.value.ok
    preview = page.locator("#cast tr").filter(has_text="Pip").get_by_role("button", name="▶ Preview")
    with page.expect_response("**/api/voices/preview") as audition:
        preview.click()
    assert audition.value.ok and audition.value.request.post_data_json["voice"] == "kokoro:bm_george"
    capture(page, "desktop-kokoro-voice")

    provider.select_option("piper")
    expect(choice).to_have_value("kokoro:bm_george")
    expect(choice.locator('option[value^="kokoro:"]')).to_have_count(1)


def test_browser_errors_and_upload_removal(page):
    error = page.get_by_role("alert")
    with page.expect_response("**/api/library"):
        page.get_by_role("button", name="Refresh", exact=True).click()
    expect(page.get_by_role("heading", name="Pick a book")).to_be_visible()
    upload(page, "not-an-epub.txt", b"plain text", "text/plain")
    expect(error).to_have_text("Choose an .epub file")
    upload(page, "corrupt.epub", b"not a zip")
    expect(error).to_contain_text("The file may be damaged; try another copy.")
    page.get_by_label("Status", exact=True).select_option("error")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Remove corrupt").click()
    expect(page.locator("#library")).to_have_text("No EPUB files found.")
    expect(page.get_by_role("heading", name="Pick a book")).to_be_visible()

    page.get_by_role("button", name="Clear filters").click()
    upload(page, "retry.epub", SAMPLE.read_bytes())
    speed = page.get_by_label("Speed")
    preview = page.get_by_role("button", name="▶ Preview").first
    speed.fill("0")
    preview.click()
    expect(error).to_have_text("Enter a speed between 0.5 and 2×.")
    speed.fill("1")
    page.route("**/api/voices/preview", lambda route: route.continue_(
        post_data=route.request.post_data_json | {"speed": 0},
    ))
    preview.click()
    expect(error).to_have_text("Enter a speed between 0.5 and 2×.")
    expect(preview).to_have_text("▶ Preview")

    def single_passage(route):
        response = route.fetch()
        state = response.json()
        state["cast"][-1].update(words=1, lines=1)
        state["chapters"][-1]["words"] = 1
        route.fulfill(response=response, json=state)

    page.route("**/api/projects/*", single_passage)
    page.locator("#library .active").click()
    expect(page.locator("#cast tr").last).to_contain_text("1 word · 1 passage")
    expect(page.locator("#chapters li").last).to_contain_text("(1 word)")
