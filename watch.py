#!/usr/bin/env python3
"""PS5 Pro stock watcher for Best Buy Canada, run by GitHub Actions every few minutes.

Reads Best Buy Canada's public stock feed (the same data its product pages use) and pushes
an alert to your phone and desktop through ntfy when a PS5 Pro is in stock. It never adds
to cart or buys anything.

Other stores aren't checked from here: Staples and Visions block GitHub's servers, and
Canada Computers doesn't show stock to them.

Settings come from environment variables (set in .github/workflows/watch.yml):
  NTFY_TOPIC   your private ntfy topic (stored as a GitHub secret)
  MAX_PRICE    ignore listings above this price (CAD), default 1150
  POSTAL_CODE  for Best Buy pickup stores, default T2P
  TEST_ALERT   "true" sends one test alert and still runs the check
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


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Language": "en-CA"})
    with urllib.request.urlopen(req, timeout=25) as r:
        text = r.read().decode("utf-8-sig", errors="replace")
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON in response: " + text[:120].replace("\n", " "))
    return json.loads(text[i:j + 1])


def money(n):
    return "${:,.2f}".format(n) if isinstance(n, (int, float)) else ""


def ntfy(title, message, click=None, priority="urgent", tags="rotating_light"):
    if not TOPIC:
        print("  (no NTFY_TOPIC secret set, alert not sent)")
        return False
    headers = {"Title": title.encode("ascii", "ignore").decode()[:200], "Priority": priority, "Tags": tags}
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


def discover():
    """Pick up new PS5 Pro listings and current prices from Best Buy's search."""
    try:
        data = get_json(BBY_SEARCH)
    except Exception as e:  # noqa: BLE001
        print("  listing search skipped:", e)
        return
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


def check(rows, hits):
    data = get_json(bby_avail_url(list(BBY_SKUS)))
    for a in data.get("availabilities") or []:
        sku = str(a.get("sku"))
        info = BBY_SKUS.get(sku, {"name": sku, "price": None})
        ship, pick = a.get("shipping") or {}, a.get("pickup") or {}
        marketplace = (a.get("sellerId") or "") not in ("", "bbyca")
        stores = [l for l in (pick.get("locations") or []) if (l.get("quantityOnHand") or 0) > 0 or l.get("hasInventory")]
        ship_ok, pick_ok = bool(ship.get("purchasable")), bool(pick.get("purchasable")) or bool(stores)
        row = ["Best Buy " + sku, info["name"], money(info["price"])]
        if not ship_ok and not pick_ok:
            rows.append(row + ["Sold out"])
        elif marketplace:
            rows.append(row + ["In stock, third-party seller (ignored)"])
        elif info["price"] and info["price"] > MAX_PRICE:
            rows.append(row + ["In stock, over the " + money(MAX_PRICE) + " cap"])
        else:
            how = []
            if ship_ok:
                how.append("Ship" + (" (qty {})".format(ship["quantityRemaining"]) if ship.get("quantityRemaining") else ""))
            if pick_ok:
                how.append("Pickup" + (": " + ", ".join((s.get("name") or "store") for s in stores[:3]) if stores else ""))
            limit = "limit {} per order".format(ship["orderLimit"]) if ship.get("orderLimit") else ""
            rows.append(row + ["IN STOCK - " + " + ".join(how)])
            hits.append((info["name"], info["price"], BBY_PRODUCT.format(sku), " | ".join(x for x in [" + ".join(how), limit] if x)))


def main():
    rows, hits, failed = [], [], False
    if TEST:
        print("Sending test alert...")
        ntfy("PS5 Pro watcher test", "Test from GitHub. If you see this, phone alerts work.",
             click=BBY_PRODUCT.format("19492009"), priority="default", tags="white_check_mark")
    print("Checking Best Buy...")
    discover()
    try:
        check(rows, hits)
    except Exception as e:  # noqa: BLE001
        failed = True
        rows.append(["Best Buy", "PS5 Pro", "", "Check failed: " + str(e)[:120]])

    for name, price, url, detail in hits:
        print("IN STOCK at Best Buy -", name, money(price), detail)
        ntfy("PS5 Pro IN STOCK - Best Buy", (name + " " + money(price) + (" | " + detail if detail else "")).strip(), click=url)

    table = ["| Store | Listing | Price | Status |", "|---|---|---|---|"]
    table += ["| " + " | ".join(c.replace("|", "/") for c in r) + " |" for r in rows]
    print("\n".join(table))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### PS5 Pro stock\n\n" + "\n".join(table) + "\n")

    if failed:
        print("Best Buy check failed. GitHub marks this run as failed so you get an email if it keeps happening.")
        sys.exit(1)


if __name__ == "__main__":
    main()
