"""Refresh prices in data/products.json and look for new products.

Runs daily from .github/workflows/update-products.yml. Standard library only.
"""
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from pathlib import Path

try:
    import photo_colour
except ImportError:  # Pillow is missing: products keep the default white
    photo_colour = None

DATA = Path(__file__).resolve().parent.parent / "data" / "products.json"
AGENT = "Mozilla/5.0 (compatible; daily-price-check/1.0)"
DELAY = 1.5           # seconds between requests
MAX_PER_CATEGORY = 30
MAX_NEW_PAGES = 15    # new product pages opened per listing page per run
STALE_DAYS = 14       # hide a product whose shop we haven't reached for this long
RECHECK_DAYS = 30     # reopen a page we left out after this long
JUMP = 0.35           # a bigger price change must be seen on two runs

# Pages that list products: (shop name, URL)
LISTINGS = [
    ("LM Electronics", "https://lmelectronics.com.bd/product-category/bldc-ceiling-fan"),
    ("Star Tech", "https://www.startech.com.bd/ceiling-fan"),
    ("BDStall sellers", "https://www.bdstall.com/light/led/"),
    ("BDStall sellers", "https://www.bdstall.com/light/led/2/"),
    ("BDStall sellers", "https://www.bdstall.com/air-conditioner/"),
    ("BDStall sellers", "https://www.bdstall.com/air-conditioner/2/"),
    ("BDStall sellers", "https://www.bdstall.com/refrigerator/"),
    ("BDStall sellers", "https://www.bdstall.com/refrigerator/2/"),
    ("TechLand", "https://www.techlandbd.com/one-ton-ac"),
    ("TechLand", "https://www.techlandbd.com/one-and-half-ton-ac"),
    ("Star Tech", "https://www.startech.com.bd/air-conditioner"),
    ("Star Tech", "https://www.startech.com.bd/refrigerator"),
]
PRICE_RANGE = {"fan": (2000, 20000), "led": (50, 2000), "ac1": (25000, 150000),
               "ac15": (28000, 200000), "fridge": (20000, 300000)}
AC_WATTS = {"ac1": 700, "ac15": 1100}  # averages for the size, as the site explains
SKIP = re.compile(r"\b(used|refurbished|second.?hand|recondition\w*|combo|pack of|set of|portable|"
                  r"rechargeable|rechargable|smart|wifi|emergency|ac.?dc|solar|remote control|stand|commercial|deep|"
                  r"chest|freezer|beverage|showcase|cassette|ceiling type)\b", re.I)


SOLD_OUT = re.compile(r"out.?of.?stock|stock.?out\b|sold.?out|discontinued", re.I)


# ---------- reading pages ----------

def number(value):
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    return round(float(m.group().replace(",", ""))) if m else None


def plain(fragment):
    fragment = re.sub(r"(?s)<!--.*?-->", " ", fragment)
    fragment = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def json_ld_product(page):
    def walk(node):
        if isinstance(node, list):
            for item in node:
                yield from walk(item)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "Product" or (isinstance(kind, list) and "Product" in kind):
                yield node
            for key in ("@graph", "mainEntity"):
                yield from walk(node.get(key))

    for block in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page):
        try:
            for product in walk(json.loads(block, strict=False)):
                return product
        except ValueError:
            continue
    return {}


def meta(page, *names):
    for tag in re.findall(r"(?is)<meta\b[^>]*>", page):
        attrs = {k.lower(): v for k, _, v in re.findall(r"""([\w:-]+)\s*=\s*(["'])(.*?)\2""", tag, re.S)}
        if (attrs.get("property") or attrs.get("name") or attrs.get("itemprop")) in names:
            return html.unescape(attrs.get("content", ""))
    return None


def parse_product(page):
    page = re.sub(r"(?s)<!--.*?-->", " ", page)
    ld = json_ld_product(page)
    offer = ld.get("offers") or {}
    if isinstance(offer, list):
        offer = offer[0] if offer else {}
    heading = re.search(r"(?is)<h1\b[^>]*>(.*?)</h1>", page)
    name = plain(heading.group(1)) if heading else plain(str(ld.get("name") or meta(page, "og:title") or ""))
    price = number(offer.get("price") or offer.get("lowPrice") or
                   meta(page, "product:sale_price:amount", "product:price:amount", "price"))
    stock = str(offer.get("availability") or meta(page, "product:availability", "og:availability") or "")
    # Some shops only say it in words, beside the product's name or on a "Stock:" line.
    beside = plain(page[heading.start():])[:1000] if heading else ""
    labelled = r"\b(?:stock|availability|status)\s*:\s*(?:out|sold|stock out|discontinued|up.?coming)"
    out = bool(SOLD_OUT.search(stock) or SOLD_OUT.search(beside) or re.search(labelled, plain(page), re.I))
    return {"name": name, "price": price, "regular": regular_price(page, price, offer), "out": out, "text": plain(page),
            "photo": photo_address(ld, page)}


def photo_address(ld, page):
    image = ld.get("image")
    while isinstance(image, list):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("url") or image.get("contentUrl")
    return image or meta(page, "og:image")


def regular_price(page, price, offer):
    """The shop's crossed-out price, if it is a believable one."""
    if not price:
        return None
    specs = offer.get("priceSpecification") or []
    for spec in specs if isinstance(specs, list) else [specs]:
        old = number(spec.get("price")) if "Strikethrough" in str(spec.get("priceType")) else None
        if old and price < old <= price * 1.7:
            return old
    start = re.search(r"(?is)<h1\b", page)
    body = page[start.start():] if start else page
    for m in re.finditer(r"(?is)<(del|s|strike)\b[^>]*>(.*?)</\1>", body[:60000]):
        old = number(plain(m.group(2)))
        if old and price < old <= price * 1.7:
            return old
    return None


def product_links(page, base):
    """Same-site links whose text or address looks like an appliance we cover."""
    found = {}
    host = urllib.parse.urlsplit(base).netloc
    for href, text in re.findall(r"""(?is)<a\b[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", page):
        url = urllib.parse.urljoin(base, html.unescape(href)).split("?")[0]
        if urllib.parse.urlsplit(url).netloc != host or not url.startswith("https://"):
            continue
        slug = urllib.parse.urlsplit(url).path.replace("-", " ").replace("/", " ")
        label = plain(text) + " " + slug
        if re.search(r"\d", slug) and not SKIP.search(label):
            found.setdefault(url, label)
    return found


# ---------- deciding what a product is ----------

def watts_in(text, low, high):
    for m in re.finditer(r"(\d{1,4}(?:\.\d)?)\s*-?\s*(?:w|watts?)\b", text, re.I):
        if low <= float(m.group(1)) <= high:
            return round(float(m.group(1)))
    return None


def tons(title):
    m = re.search(r"(\d(?:\.\d+)?)\s*-?\s*ton", title, re.I)
    return float(m.group(1)) if m else None


def classify(title, text=""):
    """Return the fields we can support from the shop's own page, or None."""
    if SKIP.search(title):
        return None
    if re.search(r"\bfan\b", title, re.I) and re.search(r"bldc", title, re.I):
        watts = watts_in(title, 20, 45)
        if not watts:
            for near in re.finditer(r"(?i)\b(?:power|watt\w*|consumption)\b(?=(.{0,40}))", text):
                watts = watts or watts_in(near.group(1), 20, 45)
        return {"category": "fan", "watts": watts, "facts": f"{watts} W, BLDC motor"} if watts else None
    if re.search(r"\bled\b", title, re.I) and re.search(r"\bbulb\b", title, re.I):
        watts = watts_in(title, 8, 16)
        if not watts:
            return None
        replaces = 60 if watts <= 10 else 75 if watts <= 13 else 100
        lumens = re.search(r"(\d[\d,]{2,5})\s*-?\s*(?:lm|lumens?)\b", title + " " + text, re.I)
        facts = f"{watts} W" + (f", {number(lumens.group(1)):,} lumens" if lumens else "")
        return {"category": "led", "watts": watts, "replaces": replaces, "facts": facts}
    inverter = re.search(r"inverter", title, re.I) and not re.search(r"non.?inverter", title, re.I)
    if inverter and re.search(r"\b(ac|air.?condition\w*)\b", title, re.I):
        size = tons(title)
        category = {1.0: "ac1", 1.5: "ac15"}.get(size)
        return {"category": category, "watts": AC_WATTS[category], "facts": f"Inverter, {size:g} ton"} if category else None
    if inverter and re.search(r"\b(refrigerator|fridge)\b", title, re.I):
        size = re.search(r"(\d{2,3})\s*-?\s*(?:l|ltr|lit\w*)\b", title, re.I)
        return {"category": "fridge", "watts": None,
                "facts": "Inverter" + (f", {size.group(1)} litres" if size else "")}
    return None


def tidy(name):
    name = re.sub(r"(?i)\s*(best\s+)?price in (bangladesh|bd).*$", "", name)
    name = re.sub(r"\s*\(\s*\d+\s*watts?\s*\)", "", name, flags=re.I)
    return name.strip(" -|,")[:90]


# ---------- applying what we read ----------

def refresh(product, page, today):
    """Update a listed product from its freshly read page. Returns True if the read was usable."""
    if page["out"]:
        product.update(available=False, checked=today)
        product.pop("pending", None)
        return True
    low, high = PRICE_RANGE[product["category"]]
    price = page["price"]
    if not price:  # shops often drop the price when a product is gone; hide it if that lasts two runs
        if product.get("pending") == "no price":
            product.update(available=False)
        product["pending"] = "no price"
        return False
    if not low <= price <= high:
        return False
    if abs(price - product["price"]) > JUMP * product["price"] and product.get("pending") != price:
        product["pending"] = price  # wait for a second run to agree
        return True
    product.pop("pending", None)
    product.update(price=price, regular=page["regular"], available=True, checked=today)
    return True


def new_product(page, url, shop, today):
    kind = classify(page["name"], page["text"])
    if not kind or page["out"] or not page["price"]:
        return None
    low, high = PRICE_RANGE[kind["category"]]
    if not low <= page["price"] <= high:
        return None
    return {"category": kind["category"], "name": tidy(page["name"]), "price": page["price"],
            "regular": page["regular"], "watts": kind["watts"],
            **({"replaces": kind["replaces"]} if "replaces" in kind else {}),
            "facts": kind["facts"], "shop": shop, "url": url,
            "firstSeen": today, "checked": today, "available": True}


# ---------- network ----------

class Web:
    def __init__(self):
        self.robots = {}

    def allowed(self, url):
        root = "https://" + urllib.parse.urlsplit(url).netloc
        if root not in self.robots:
            rules = urllib.robotparser.RobotFileParser()
            try:
                rules.parse(self.read(root + "/robots.txt").splitlines())
            except urllib.error.HTTPError as e:
                rules.parse([] if e.code in (404, 410) else ["User-agent: *", "Disallow: /"])
            except OSError:
                rules.parse(["User-agent: *", "Disallow: /"])
            self.robots[root] = rules
        return self.robots[root].can_fetch(AGENT, url)

    def read(self, url):
        return self.fetch(url).decode("utf-8", "replace")

    def fetch(self, url):
        time.sleep(DELAY)
        request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "text/html,*/*"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read(6_000_000)

    def get(self, url):
        if not self.allowed(url):
            raise PermissionError("not allowed by the shop's robots.txt, or it couldn't be read")
        return self.read(url)


def colour(web, page, url, category):
    """The product's real colour from the shop's text or photo, or None if we can't tell."""
    if not photo_colour:
        return None
    # Shops that list several fan colours are caught by the photo instead.
    stated = photo_colour.from_text(page["text"])
    if stated or not page["photo"]:
        return stated
    address = urllib.parse.urljoin(url, page["photo"])
    try:
        if address.startswith("https://") and web.allowed(address):
            return photo_colour.from_photo(web.fetch(address), category)
    except Exception as e:  # a bad photo should never stop the price update
        print(f"No colour from {address}: {e}")
    return None


def main():
    data = json.loads(DATA.read_text("utf-8"))
    products = data["products"]
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=6))).date().isoformat()
    web, log, checked, added = Web(), [], 0, 0

    for p in products:
        before = (p["price"], p["available"])
        try:
            if refresh(p, parse_product(web.get(p["url"])), today):
                checked += 1
            else:
                log.append(f"No usable price: {p['name']} ({p['url']})")
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                p["available"] = False
            log.append(f"HTTP {e.code}: {p['name']} ({p['url']})")
        except (OSError, ValueError) as e:
            log.append(f"{e}: {p['name']} ({p['url']})")
        age = datetime.date.fromisoformat(today) - datetime.date.fromisoformat(p["checked"])
        if age.days > STALE_DAYS:
            p["available"] = False
        if before != (p["price"], p["available"]):
            log.append(f"Changed: {p['name']}: {before} -> {(p['price'], p['available'])}")

    # Pages left out recently, so they don't use up each day's MAX_NEW_PAGES.
    left_out = {u: d for u, d in data.get("leftOut", {}).items()
                if (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(d)).days < RECHECK_DAYS}
    data["leftOut"] = left_out
    known = {p["url"].rstrip("/") for p in products}
    names = {re.sub(r"\W", "", p["name"].lower()) + p["shop"] for p in products}
    for shop, listing in LISTINGS:
        try:
            links = product_links(web.get(listing), listing)
        except (OSError, ValueError) as e:
            log.append(f"Listing not read, {e}: {listing}")
            continue
        candidates = [u for u, label in links.items() if u.rstrip("/") not in known and u not in left_out
                      and looks_relevant(label)]
        log.append(f"{listing}: {len(links)} links, {len(candidates)} to look at")
        for url in candidates[:MAX_NEW_PAGES]:
            known.add(url.rstrip("/"))
            try:
                page = parse_product(web.get(url))
                item = new_product(page, url, shop, today)
            except (OSError, ValueError) as e:
                log.append(f"{e}: {url}")
                continue
            if not item:
                left_out[url] = today
                log.append(f"Left out: {url}")
                continue
            key = re.sub(r"\W", "", item["name"].lower()) + shop
            shown = sum(p["available"] and p["category"] == item["category"] for p in products)
            if key in names or shown >= MAX_PER_CATEGORY:
                continue
            names.add(key)
            item["color"] = colour(web, page, url, item["category"]) or "white"
            products.append(item)
            added += 1
            log.append(f"Added: {item['name']} at {item['price']} ({item['facts']}, {item['color']})")

    summary = f"{checked} listed products checked, {added} new products added."
    print("\n".join(log + [summary]))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(summary + "\n\n" + "\n".join("- " + line for line in log) + "\n")
    if not checked:
        sys.exit("No product could be checked, so nothing was saved.")
    data["updated"] = today
    DATA.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", "utf-8")


def looks_relevant(label):
    return bool(re.search(r"(?i)bldc|led.*bulb|bulb.*led|inverter", label)) and not re.search(r"(?i)non.?inverter", label)


if __name__ == "__main__":
    main()
