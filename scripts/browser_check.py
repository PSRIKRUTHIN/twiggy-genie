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
        return route.fulfill(json={"memory": {}, "weather": {
            "city": "Hyderabad", "meal_slot": "Dinner", "temperature_c": 24,
            "sky": "partly cloudy", "available": True, "observed_at": "2026-12-27T19:15"}})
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
    page.set_viewport_size(dict(width=1366, height=850))
    page.get_by_text("partly cloudy", exact=False).first.wait_for()
    composer = page.get_by_label("Message Genie")
    new = page.get_by_role("button", name="New chat", exact=True)
    welcome = page.get_by_text("What would you like to eat", exact=False)
    selected = page.locator('aside button[aria-current="true"]')
    selected.wait_for()
    first_title = "Recommend three suitable dinner"
    old = page.locator("aside button").filter(has_text=first_title)
    def cart_state():
        return page.evaluate("""async () => {
          const r = await fetch('/api/cart', {headers:{'X-Twiggy-Session':'browser'}});
          if (!r.ok) throw Error('Unable to verify test cart');
          const {items, budget_limit, total, user_id} = await r.json();
          return {items, budget_limit, total, user_id};
        }""")

    saved_cart = cart_state()
    assert saved_cart["items"]
    composer.fill("old draft")
    new.click()
    welcome.wait_for()
    assert composer.evaluate("el => el === document.activeElement && !el.value")
    assert not selected.count() and not page.locator("table").count()
    assert cart_state() == saved_cart
    new.click()
    old.click()
    selected.wait_for()
    page.locator("section").get_by_text(first_title, exact=False).first.wait_for()
    new.click()
    with page.expect_request("**/api/chat/stream") as req:
        composer.fill("Show my cart and preview my order.")
        page.get_by_label("Send message").click()
    assert not {"conversation_id", "preview_ref"} & req.value.post_data_json.keys()
    confirm = page.get_by_text("Confirm & Place Simulated Order", exact=True)
    confirm.wait_for()
    selected.wait_for()
    page.reload()
    confirm.wait_for()
    page.set_viewport_size(dict(width=390, height=850))
    new.click()
    welcome.wait_for()
    assert not confirm.count()
    assert cart_state() == saved_cart
    page.get_by_role("button", name="Chats", exact=True).click()
    old.click()
    page.locator("section").get_by_text(first_title, exact=False).first.wait_for()
    page.get_by_role("button", name="Chats", exact=True).click()
    assert page.locator("aside button").filter(has_text="IST").count() == 2
    page.locator("aside").get_by_text("New chat", exact=True).click()
    welcome.wait_for()
    assert not old.is_visible()
    # Delay a history read even after it has reached the browser.
    page.evaluate("""() => {
      const original = window.fetch;
      window.fetch = async (...args) => {
        const r = await original(...args);
        if (String(args[0]).includes('/api/conversations/'))
          await new Promise(resolve => {window.releaseHistory = resolve});
        return r;
      };
    }""")
    page.get_by_role("button", name="Chats", exact=True).click()
    old.click()
    page.wait_for_function("typeof window.releaseHistory === 'function'")
    new.click()
    page.evaluate("window.releaseHistory()")
    page.wait_for_timeout(250)
    assert welcome.is_visible() and not selected.count()
    # Simulate a buffered SSE response that completes despite AbortController.
    page.evaluate("""() => {
      const original = window.fetch;
      window.fetch = (url, options) => {
        if (!String(url).endsWith('/api/chat/stream')) return original(url, options);
        window.requestBody = JSON.parse(options.body);
        window.streamSignal = options.signal;
        return Promise.resolve(new Response(new ReadableStream({
          start(c) {
            const send = text => c.enqueue(new TextEncoder().encode(text));
            send('event: token\\n' + 'data: {"text":"Streaming fixture"}\\n\\n');
            window.finishStream = () => {
              send('event: done\\n' + 'data: {"conversation_id":"stale","reply":"Late result"}\\n\\n');
              c.close();
            };
          }
        })));
      };
    }""")
    composer.fill("Suggest dinner")
    page.get_by_label("Send message").click()
    page.get_by_text("Streaming fixture", exact=True).wait_for()
    new.click()
    assert page.evaluate("streamSignal.aborted && !requestBody.preview_ref && !requestBody.conversation_id")
    page.evaluate("finishStream()")
    page.wait_for_timeout(250)
    assert welcome.is_visible() and not selected.count()
    assert page.evaluate("!Object.keys(sessionStorage).some(k=>k.startsWith('twiggy.chat.'))")
    assert page.locator("header .tabular-nums").first.inner_text() == "1"
    page.reload()
    welcome.wait_for()
    page.set_viewport_size(dict(width=1366, height=850))
    print("Desktop/mobile New Chat, history, cart, preview, refresh, delayed load and SSE passed", flush=True)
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
