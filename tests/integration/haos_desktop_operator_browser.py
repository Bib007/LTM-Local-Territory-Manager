"""Chromium views the real Desktop ingress through one isolated request adapter."""
from http.client import HTTPConnection
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

PREFIX = "/api/hassio_ingress/desktop-fictional-smoke-123"
ORIGIN = "https://desktop-fixture.invalid"
ALLOWED = {"/", "/operator.js", "/operator.css", "/api/bootstrap", "/api/state",
           "/api/profiles/activate", "/api/login", "/api/mutate",
           "/api/portal/connection-test", "/api/logout"}


def relay(route):
    req = route.request
    url = urlsplit(req.url)
    target = url.path.removeprefix(PREFIX)
    if (f"{url.scheme}://{url.netloc}" != ORIGIN or not url.path.startswith(PREFIX + "/")
            or url.query or target not in ALLOWED or req.method not in ("GET", "POST")):
        route.abort()
        return
    keep = {"content-type", "x-ltm-haos-desktop", "x-distrikt-token", "cookie", "origin"}
    headers = {key: value for key, value in req.all_headers().items() if key.lower() in keep}
    headers["X-Forwarded-Prefix"] = PREFIX
    conn = HTTPConnection("172.30.32.11", 8099, timeout=16)
    try:
        conn.request(req.method, target, body=req.post_data_buffer, headers=headers)
        response = conn.getresponse()
        omit = {"connection", "transfer-encoding", "content-length", "server", "date"}
        route.fulfill(status=response.status, headers={
            key: value for key, value in response.getheaders() if key.lower() not in omit
        }, body=response.read())
    finally:
        conn.close()


def main():
    name = "Fiktiv CI administrator"
    password = "Fictional HAOS password 20!"
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True, args=["--disable-dev-shm-usage"])
        context = browser.new_context(service_workers="block")
        context.route("**/*", relay)
        page = context.new_page()
        page.goto(ORIGIN + PREFIX + "/")
        login = page.locator("#login")
        def authenticate():
            login.locator("[name=name]").fill(name)
            login.locator("[name=password]").fill(password)
            page.locator("#submit-account").click()
            expect(page.locator("#workspace")).to_be_visible(timeout=12000)
        expect(page.locator("#submit-account")).to_have_text("Opret administrator")
        authenticate()
        page.locator("#toggle").click()
        origin = page.locator("#origin-form")
        expect(origin).to_be_visible()
        origin.locator("[name=origin]").fill("https://portal.example.test")
        origin.locator("button").click()
        expect(page.locator("#settings")).to_contain_text("https://portal.example.test")
        page.locator("#probe").click()
        expect(page.locator("#feedback")).to_have_text(
            "Den fiktive Portal svarede med sin bekræftede identitet. Synkronisering er stadig låst.", timeout=15000)
        page.locator("#logout").click()
        expect(page.locator("#submit-account")).to_have_text("Log ind")
        authenticate()
        expect(page.locator("#settings")).to_contain_text("https://portal.example.test")
        context.close()
    print("Chromium verified authenticated-but-disabled peer status and re-login with the same fictional account.")


if __name__ == "__main__":
    main()
