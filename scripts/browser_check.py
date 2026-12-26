"""Optional local Chromium acceptance check. Run via scripts.test_isolated."""
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

base = os.environ["TEST_BACKEND_URL"]
assert base.startswith("http://127.0.0.1:") and os.environ["TWIGGY_ISOLATED"] == "1"
assert not os.environ.get("GROQ_API_KEY")
dist = Path("dist").resolve()
shots = Path(tempfile.mkdtemp(prefix="twiggy-views-"))
print("Local screenshots", shots, flush=True)
errors = []


def local(route):
    url = route.request.url
    path = urlsplit(url).path
    if not url.startswith(base + "/"):
        return route.abort()
    if path == "/api/recommendations/context":
        return route.fulfill(json={"memory": {}, "weather": {}})
    if path.startswith("/api/"):
        return route.continue_()
    file = (dist / (path.lstrip("/") or "index.html")).resolve()
    if dist not in file.parents or not file.is_file():
        return route.fulfill(status=404)
    return route.fulfill(path=file, content_type="text/javascript" if path.endswith(".js") else None)


def inspect(name):
    for width in (360, 390, 768, 1024, 1366, 1920):
        page.set_viewport_size(dict(width=width, height=850))
        page.wait_for_timeout(120)
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if overflow > 1:
            errors.append((name, width, overflow))
        page.screenshot(path=shots / f"{name}-{width}.png", animations="disabled")
    print(name, "checked", errors, flush=True)


with sync_playwright() as driver:
    browser = driver.chromium.launch(headless=True)
    page = browser.new_page()
    page.set_default_timeout(25000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", local)
    page.goto(base)
    page.get_by_text("Start Ordering", exact=True).wait_for()
    assert page.locator("main img").first.evaluate("el=>el.naturalWidth>0")
    inspect("home")
    page.get_by_text("Start Ordering", exact=True).click()
    page.locator('form input').first.fill("Local Tester")
    email = "qa-"+secrets.token_hex(5)+"@example.com"
    password = secrets.token_hex(12)
    page.get_by_label("Email address").fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.locator("form select").first.select_option(label="Hyderabad")
    page.locator("form button[type=submit]").click()
    page.get_by_label("Message Genie").wait_for()
    page.wait_for_timeout(700)
    assert page.context.cookies()[0]["httpOnly"]
    assert "twiggy_local" not in page.evaluate("document.cookie")
    assert page.evaluate("Object.values(localStorage).concat(Object.values(sessionStorage)).every(v=>!v.includes('eyJ'))")
    page.set_viewport_size(dict(width=1366,height=850))
    page.get_by_text("Sign out", exact=True).click()
    page.get_by_text("Start Ordering",exact=True).wait_for()
    assert not page.context.cookies()
    page.reload()
    page.get_by_text("Sign in",exact=True).click()
    page.get_by_label("Email address").fill(email)
    page.get_by_label("Password",exact=True).fill(password)
    page.locator("form button[type=submit]").click()
    page.get_by_label("Message Genie").wait_for()
    page.get_by_text("Discover",exact=True).click()
    page.get_by_text("View menu",exact=False).first.click()
    page.locator("button:enabled").filter(has_text="Add").first.click()
    page.get_by_text("Added ",exact=False).first.wait_for()
    page.route("**/api/auth/session", lambda r:r.fulfill(status=503, json={}), times=1)
    page.reload()
    page.get_by_label("Message Genie").wait_for()
    assert page.locator("header .tabular-nums").first.inner_text() == "1"
    print("Browser login, HttpOnly, logout, cart restoration after 503 passed",flush=True)
    page.evaluate("Object.defineProperty(navigator,'mediaDevices',{value:undefined,configurable:true})")
    page.get_by_label("Record voice order").click()
    page.get_by_text("Recording is unavailable",exact=False).wait_for()
    page.wait_for_timeout(4700)
    page.get_by_label("Message Genie").fill("Recommend three suitable dinner options in Hyderabad under ₹400.")
    page.get_by_label("Send message").click()
    page.locator("table tbody tr").first.wait_for()
    assert page.locator("table tbody tr").count() == 3
    inspect("chat")
    page.get_by_label("Toggle color theme").click()
    page.get_by_text("Groups",exact=True).click()
    page.get_by_placeholder("Friday lunch").fill("Friday lunch")
    restaurant = page.get_by_label("Restaurant",exact=True)
    page.wait_for_function("document.querySelectorAll('select[aria-label=Restaurant] option').length>1")
    restaurant.select_option(value=restaurant.locator("option:enabled").nth(1).get_attribute("value"))
    page.get_by_text("Create group order",exact=True).click()
    page.get_by_text("Browse menu",exact=True).click()
    page.get_by_text("Add to group",exact=False).first.click()
    page.get_by_text("Remove",exact=True).first.wait_for()
    page.wait_for_timeout(4700)
    inspect("group")
    page.get_by_text("Evals",exact=True).click()
    page.get_by_text("Evidence by intent",exact=True).wait_for()
    inspect("evaluation")
    page.context.clear_cookies()
    page.reload()
    page.get_by_text("Start Ordering",exact=True).wait_for()
    print("Browser missing session passed",flush=True)
    # Separate HTTPS sites simulated by Chromium routing, with no traffic to either host.
    policy = browser.new_page()
    def virtual(route):
        if route.request.url.startswith("https://frontend.invalid/"):
            return route.fulfill(content_type="text/html",body="<main>Cookie policy</main>")
        if not route.request.url.startswith("https://api.example/"):
            return route.abort()
        headers = {"Access-Control-Allow-Origin":"https://frontend.invalid",
                   "Access-Control-Allow-Credentials":"true"}
        if route.request.url.endswith("/issue"):
            headers["Set-Cookie"] = "__Host-twiggy=opaque; Path=/; Secure; HttpOnly; SameSite=None; Partitioned"
        sent = "__Host-twiggy=opaque" in route.request.all_headers().get("cookie","")
        return route.fulfill(headers=headers,body="yes" if sent else "no")
    policy.route("**/*",virtual)
    policy.goto("https://frontend.invalid/")
    policy.evaluate("fetch('https://api.example/issue',{credentials:'include'})")
    policy.reload()
    assert policy.evaluate("fetch('https://api.example/read',{credentials:'include'}).then(r=>r.text())") == "yes"
    print("Chromium synthetic HTTPS cross-site partitioned cookie reload passed",flush=True)
    browser.close()
assert not errors, errors
