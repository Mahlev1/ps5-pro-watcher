#!/usr/bin/env python3
"""PS5 Pro stock watcher, run by GitHub Actions every few minutes.

Checks Best Buy Canada (public stock feed) plus the PS5 Pro product pages at
Canada Computers, Staples and Visions, and pushes an alert to your phone and
desktop through ntfy when one is in stock. It never adds to cart or buys.

Settings come from environment variables (set in .github/workflows/watch.yml):
  NTFY_TOPIC   your private ntfy topic (stored as a GitHub secret)
  MAX_PRICE    ignore Best Buy listings above this price (CAD), default 1150
  POSTAL_CODE  for Best Buy pickup stores, default T2P
  TEST_ALERT   "true" sends one test alert and still runs the checks
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request

TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
MAX_PRICE = float(os.environ.get("MAX_PRICE") or 1150)
POSTAL = (os.environ.get("POSTAL_CODE") or "T2P").strip().upper()
TEST = (os.environ.get("TEST_ALERT") or "").lower() == "true"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

# ---------------- Best Buy Canada ----------------
BBY_SKUS = {
    "18477929": {"name": "PlayStation 5 Pro Console", "price": 1099.95},
    "19492009": {"name": "PlayStation 5 Pro Console", "price": 1099.99},
    "19579772": {"name": "PlayStation 5 Pro Console (marketplace seller)", "price": None},
}
BBY_SEARCH = "https://www.bestbuy.ca/api/v2/json/search?lang=en-CA&query=playstation%205%20pro%20console&pageSize=48"
BBY_PRODUCT = "https://www.bestbuy.ca/en-ca/product/{}"
CONSOLE_RE = re.compile(r"(playstation\s*5|ps5)\s*pro", re.I)
ACCESSORY_RE = re.compile(
    r"\b(for|compatible|stand|cover|skin|case|charg\w*|cooling|disc drive|dock|headset|controller(?! bundle)|cable|mount|fan|"
    r"faceplate|plate|warranty|protection plan|game)\b", re.I)


def bby_avail_url(skus):
    return ("https://www.bestbuy.ca/ecomm-api/availability/products?accept=application%2Fvnd.bestbuy.standardproduct.v1%2Bjson"
            "&accept-language=en-CA&locations=&postalCode=" + urllib.parse.quote(POSTAL) +
            "&skus=" + "%7C".join(urllib.parse.quote(s) for s in skus))


# ---------------- Other stores (product pages, need a real browser) ----------------
def parse_cc(t):
    m = re.search(r"\navailability\s*\n", t)
    if not m:
        return None
    seg = t[m.start():m.start() + 400]
    online = "sold out online" not in seg
    store = "sold out at all locations" not in seg
    if not online and not store:
        return False, "Sold out online and in stores"
    if not re.search(r"in stock|available|ship|pick|store|online", seg):
        return False, "Couldn't read stock"
    return True, " + ".join(x for x in [online and "Online", store and "In store (check which)"] if x)


def parse_staples(t):
    i = t.find("ways to get your order")
    if i < 0:
        return None
    ways = t[i:i + 300]
    ship = not re.search(r"delivery (currently )?unavailable", ways)
    store = "out of stock at your store" not in ways and not re.search(r"(^|\n)0 in stock", ways)
    if not ship and not store:
        return False, "Sold out (delivery and nearest store)"
    where = re.search(r"pickup in store at ([^\n]+)", ways)
    pick = "Pickup" + (" at " + where.group(1).strip() if where else "")
    return True, " + ".join(x for x in [ship and "Delivery", store and pick] if x)


def parse_visions(t):
    m = re.search(r"online availability:\s*([^\n]+)", t)
    if not m:
        return None
    v = m.group(1).strip()
    if re.search(r"out of stock|sold out|unavailable|not available", v) or not re.search(r"in stock|available", v):
        return False, "Online: " + v
    return True, "Online: " + v


STORES = [
    ("Canada Computers", "PlayStation 5 Pro Digital Edition",
     "https://www.canadacomputers.com/en/playstation/263621/sony-playstation-5-pro-digital-edition-1000046547-1000050805.html", parse_cc),
    ("Staples", "Sony PlayStation 5 Pro Console",
     "https://www.staples.ca/products/3103551-en-sony-playstation-5-pro-console", parse_staples),
    ("Visions", "PlayStation 5 Pro Console",
     "https://www.visions.ca/playstation-5-pro-console-1000050805", parse_visions),
]
BLOCK_TERMS = ["access denied", "captcha", "verify you are human", "are you a robot", "just a moment", "performing security verification"]


# ---------------- helpers ----------------
def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Language": "en-CA"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8-sig", errors="replace")


def json_from(text):
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON in response: " + text[:120].replace("\n", " "))
    return json.loads(text[i:j + 1])


def first_price(t):
    m = re.search(r"\$\s?([\d,]+\.\d\d)", t)
    return float(m.group(1).replace(",", "")) if m else None


def money(n):
    return "${:,.2f}".format(n) if isinstance(n, (int, float)) else ""


def ascii_only(s):
    return s.encode("ascii", "ignore").decode()


def ntfy(title, message, click=None, priority="urgent", tags="rotating_light"):
    if not TOPIC:
        print("  (no NTFY_TOPIC secret set, alert not sent)")
        return False
    headers = {"Title": ascii_only(title)[:200], "Priority": priority, "Tags": tags}
    if click and click.startswith("https://"):
        headers["Click"] = click
    req = urllib.request.Request("https://ntfy.sh/" + urllib.parse.quote(TOPIC), data=message.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            ok = '"event":"message"' in r.read().decode("utf-8", errors="replace")
        print("  ntfy:", "sent" if ok else "no confirmation")
        return ok
    except Exception as e:  # noqa: BLE001
        print("  ntfy failed:", e)
        return False


# ---------------- checks ----------------
class Browser:
    """Lazy Playwright Chromium, only started when a page needs it."""

    def __init__(self):
        self.pw = self.browser = self.page = None

    def get_page(self):
        if not self.page:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
            self.browser = self.pw.chromium.launch()
            self.page = self.browser.new_page(locale="en-CA", viewport={"width": 1366, "height": 900})
        return self.page

    def text(self, url, ready=None, wait_s=20):
        page = self.get_page()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        t = ""
        for _ in range(max(1, wait_s * 2)):
            t = page.inner_text("body").lower()
            if ready is None or ready(t):
                break
            page.wait_for_timeout(500)
        return t

    def close(self):
        try:
            if self.browser:
                self.browser.close()
            if self.pw:
                self.pw.stop()
        except Exception:  # noqa: BLE001
            pass


def bby_json(url, browser):
    try:
        return json_from(http_get(url))
    except Exception as e:  # noqa: BLE001
        print("  direct request failed (" + str(e)[:80] + "), trying the browser")
        return json_from(browser.text(url, ready=lambda t: "{" in t, wait_s=10))


def check_bestbuy(browser, rows, hits):
    try:
        data = bby_json(BBY_SEARCH, browser)
        for p in data.get("products") or []:
            sku, name = str(p.get("sku") or ""), str(p.get("name") or "")
            if not sku or not CONSOLE_RE.search(name) or ACCESSORY_RE.search(name):
                continue
            low = name.lower()
            if "open box" in low or "refurbished" in low:
                continue
            price = p.get("salePrice") or p.get("regularPrice")
            if sku not in BBY_SKUS:
                print("  new Best Buy listing:", sku, name)
            BBY_SKUS[sku] = {"name": name, "price": float(price) if price else BBY_SKUS.get(sku, {}).get("price")}
    except Exception as e:  # noqa: BLE001
        print("  Best Buy listing search skipped:", e)

    data = bby_json(bby_avail_url(list(BBY_SKUS)), browser)
    for a in data.get("availabilities") or []:
        sku = str(a.get("sku"))
        info = BBY_SKUS.get(sku, {"name": sku, "price": None})
        ship, pick = a.get("shipping") or {}, a.get("pickup") or {}
        seller = a.get("sellerId") or ""
        marketplace = seller not in ("", "bbyca")
        stores = [l for l in (pick.get("locations") or []) if (l.get("quantityOnHand") or 0) > 0 or l.get("hasInventory")]
        ship_ok, pick_ok = bool(ship.get("purchasable")), bool(pick.get("purchasable")) or bool(stores)
        url = BBY_PRODUCT.format(sku)
        label = "Best Buy " + sku
        if not ship_ok and not pick_ok:
            rows.append((label, info["name"], money(info["price"]), "Sold out"))
            continue
        if marketplace:
            rows.append((label, info["name"], money(info["price"]), "In stock, third-party seller (ignored)"))
            continue
        if info["price"] and info["price"] > MAX_PRICE:
            rows.append((label, info["name"], money(info["price"]), "In stock, over the " + money(MAX_PRICE) + " cap"))
            continue
        how = []
        if ship_ok:
            how.append("Ship" + (" (qty {})".format(ship["quantityRemaining"]) if ship.get("quantityRemaining") else ""))
        if pick_ok:
            how.append("Pickup" + (": " + ", ".join((s.get("name") or "store") for s in stores[:3]) if stores else ""))
        limit = "limit {} per order".format(ship["orderLimit"]) if ship.get("orderLimit") else ""
        detail = " | ".join(x for x in [" + ".join(how), limit] if x)
        rows.append((label, info["name"], money(info["price"]), "IN STOCK - " + " + ".join(how)))
        hits.append(("Best Buy", info["name"], info["price"], url, detail))


def check_store(browser, store, rows, hits):
    retailer, name, url, parse = store
    t = browser.text(url, ready=lambda x: parse(x) is not None)
    r = parse(t)
    if r is None:
        why = "Site blocked the check" if any(b in t for b in BLOCK_TERMS) else "Page didn't show stock info"
        rows.append((retailer, name, "", why))
        return
    ok, status = r
    m = re.search(r"playstation\W*5 pro", t)
    price = first_price(t[m.start():] if m else t)
    rows.append((retailer, name, money(price), ("IN STOCK - " if ok else "") + status))
    if ok:
        hits.append((retailer, name, price, url, status))


def main():
    rows, hits = [], []
    bby_failed = False
    browser = Browser()
    try:
        if TEST:
            print("Sending test alert...")
            ntfy("PS5 Pro watcher test", "Test from GitHub. If you see this, phone alerts work.",
                 click=BBY_PRODUCT.format("19492009"), priority="default", tags="white_check_mark")
        print("Checking Best Buy...")
        try:
            check_bestbuy(browser, rows, hits)
        except Exception as e:  # noqa: BLE001
            bby_failed = True
            rows.append(("Best Buy", "PS5 Pro", "", "Check failed: " + str(e)[:120]))
        for store in STORES:
            print("Checking " + store[0] + "...")
            try:
                check_store(browser, store, rows, hits)
            except Exception as e:  # noqa: BLE001
                rows.append((store[0], store[1], "", "Check failed: " + str(e)[:120]))
    finally:
        browser.close()

    for retailer, name, price, url, detail in hits:
        print("IN STOCK at", retailer, "-", name, money(price), detail)
        ntfy("PS5 Pro IN STOCK - " + retailer, (name + " " + money(price) + (" | " + detail if detail else "")).strip(), click=url)

    table = ["| Store | Listing | Price | Status |", "|---|---|---|---|"]
    table += ["| {} | {} | {} | {} |".format(*(c.replace("|", "/") for c in r)) for r in rows]
    print("\n".join(table))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### PS5 Pro stock\n\n" + "\n".join(table) + "\n")

    if bby_failed:
        print("Best Buy check failed. GitHub marks this run as failed so you get an email if it keeps happening.")
        sys.exit(1)


if __name__ == "__main__":
    main()
