"""
J97 Watcher: checks eBay for newly listed Carhartt J97 jackets in M / L
and sends a push notification to your phone (via the free ntfy app).

Runs once per call. Schedule it (GitHub Actions, cron, etc.) every few minutes.
Remembers listings it has already sent in seen.json so you never get repeats.

Needs these environment variables:
  EBAY_CLIENT_ID      your eBay Production App ID (Client ID)
  EBAY_CLIENT_SECRET  your eBay Production Cert ID (Client Secret)
  NTFY_TOPIC          a long random name you subscribe to in the ntfy app
"""

import base64
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

# ---------------- settings you can change ----------------
SEARCHES = ["carhartt j97", "j97 detroit jacket"]
SIZES = ["M", "L"]                 # eBay "Size" values to allow
MAX_PRICE = 250                    # USD, item price (shipping not included)
CATEGORY_ID = "57988"              # eBay: Men's Coats, Jackets & Vests
# words that usually mean a replica, a different model, or not a jacket
BLOCK_WORDS = [
    "point collar", "style", "inspired", "replica", "custom", "rework",
    "youth", "kids", "women", "wj97", "yyj97", "vest", "sherpa",
    "j01", "j001", "j130", "j141", "cut off", "cropped",
]
SEEN_FILE = Path(__file__).with_name("seen.json")
MAX_SEEN = 3000                    # keep the memory file small
# ---------------------------------------------------------

EBAY_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"


def http(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def get_token(client_id, client_secret):
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }).encode()
    resp = http(EBAY_TOKEN_URL, data=body, method="POST", headers={
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    return json.loads(resp)["access_token"]


def search(token, query):
    params = {
        "q": query,
        "category_ids": CATEGORY_ID,
        "filter": f"price:[..{MAX_PRICE}],priceCurrency:USD,"
                  "buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER}",
        "aspect_filter": f"categoryId:{CATEGORY_ID},Size:{{{'|'.join(SIZES)}}}",
        "sort": "newlyListed",
        "limit": "100",
    }
    url = EBAY_SEARCH_URL + "?" + urllib.parse.urlencode(params, safe=":{}|[].,")
    resp = http(url, headers={
        "Authorization": f"Bearer {token}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
    })
    return json.loads(resp).get("itemSummaries", [])


def looks_right(item):
    title = item.get("title", "").lower()
    if not re.search(r"\bj\s?-?97\b", title):
        return False
    return not any(w in title for w in BLOCK_WORDS)


def notify(topic, item):
    price = item.get("price", {}).get("value", "?")
    ship = ""
    opts = item.get("shippingOptions") or []
    if opts and opts[0].get("shippingCost"):
        ship = f" + ${opts[0]['shippingCost'].get('value', '?')} ship"
    kind = "AUCTION" if "AUCTION" in item.get("buyingOptions", []) else "Buy now"
    if "BEST_OFFER" in item.get("buyingOptions", []):
        kind += " / offers"
    cond = item.get("condition", "")
    title = item.get("title", "")[:120]
    link = item.get("itemWebUrl", "")
    msg = f"${price}{ship} | {kind} | {cond}\n{title}"
    http(f"https://ntfy.sh/{topic}", data=msg.encode("utf-8"), method="POST", headers={
        "Title": "New J97 on eBay",
        "Click": link,
        "Priority": "high",
        "Tags": "rotating_light",
    })


def main():
    cid = os.environ.get("EBAY_CLIENT_ID")
    secret = os.environ.get("EBAY_CLIENT_SECRET")
    topic = os.environ.get("NTFY_TOPIC")
    if not (cid and secret and topic):
        sys.exit("Missing EBAY_CLIENT_ID, EBAY_CLIENT_SECRET or NTFY_TOPIC")

    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else []
    first_run = not seen
    seen_set = set(seen)

    token = get_token(cid, secret)
    new_items = []
    for q in SEARCHES:
        for item in search(token, q):
            iid = item.get("itemId")
            if iid and iid not in seen_set and looks_right(item):
                new_items.append(item)
            if iid:
                seen_set.add(iid)
                seen.append(iid)

    # On the very first run, just remember what's already listed (no spam).
    if first_run:
        print(f"First run: remembered {len(seen_set)} existing listings, no alerts sent.")
    else:
        sent = set()
        for item in new_items:
            if item["itemId"] in sent:
                continue
            notify(topic, item)
            sent.add(item["itemId"])
            print("Alerted:", item.get("title"))
        print(f"Done. {len(sent)} new alert(s).")

    seen = list(dict.fromkeys(seen))[-MAX_SEEN:]
    SEEN_FILE.write_text(json.dumps(seen))


if __name__ == "__main__":
    main()
