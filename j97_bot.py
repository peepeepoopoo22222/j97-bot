"""
Carhartt Detroit Watcher: checks eBay for newly listed Carhartt Detroit jackets
(J97, J01, and listings that just say "Detroit jacket") in M / L, and sends a
push notification to your phone (via the free ntfy app).

Runs once per call. Schedule it (GitHub Actions, cron-job.org, etc.) every few minutes.
Remembers listings it has already seen in seen.json so you never get repeats.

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
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ---------------- settings you can change ----------------
SEARCHES = [
    "carhartt j97",
    "j97 detroit jacket",
    "carhartt j01",
    "carhartt detroit jacket",
    "vintage carhartt detroit",
]
SIZES = ["M", "L"]                 # eBay "Size" values to allow
CATEGORY_ID = "57988"              # eBay: Men's Coats, Jackets & Vests

# Max item price (USD, shipping not included) for each kind of jacket
MAX_PRICE = {
    "J97": 250,
    "J01": 175,
    "Detroit": 200,   # listings that say "Detroit" but no J97/J01 in the title
}

# Words that usually mean a replica, a different model, a modern reissue,
# or not the jacket you want. Any listing with one of these is skipped.
BLOCK_WORDS = [
    "point collar", "style", "inspired", "replica", "custom", "rework",
    "youth", "kids", "women", "wj97", "wj01", "yyj97", "vest", "sherpa",
    "j001", "j130", "j131", "j141", "j14 ", "santa fe", "active jacket",
    "hood", "chore", "cut off", "cropped",
    "iconic", "103828", "relaxed", "rugged flex", "wip", "nwt", "nwot",
    "new with tags", "tall",
]
SEEN_FILE = Path(__file__).with_name("seen.json")
MAX_SEEN = 6000                    # keep the memory file small
# ---------------------------------------------------------

EBAY_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"


def http(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        where = url.split("?")[0]
        sys.exit(f"HTTP {e.code} from {where}\neBay/ntfy said: {body}")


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
        "filter": f"price:[..{max(MAX_PRICE.values())}],priceCurrency:USD,"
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


def kind_of(item):
    """Return 'J97', 'J01', 'Detroit', or None if we don't want it."""
    title = " " + item.get("title", "").lower() + " "
    if any(w in title for w in BLOCK_WORDS):
        return None
    if "carhartt" not in title and "carhart" not in title:
        return None
    if re.search(r"\bj\s?-?97\b", title):
        kind = "J97"
    elif re.search(r"\bj\s?-?0?1\b", title):
        kind = "J01"
    elif "detroit" in title:
        kind = "Detroit"
    else:
        return None
    try:
        price = float(item.get("price", {}).get("value", "inf"))
    except ValueError:
        return None
    return kind if price <= MAX_PRICE[kind] else None


def notify(topic, item, kind):
    price = item.get("price", {}).get("value", "?")
    ship = ""
    opts = item.get("shippingOptions") or []
    if opts and opts[0].get("shippingCost"):
        ship = f" + ${opts[0]['shippingCost'].get('value', '?')} ship"
    buy = "AUCTION" if "AUCTION" in item.get("buyingOptions", []) else "Buy now"
    if "BEST_OFFER" in item.get("buyingOptions", []):
        buy += " / offers"
    cond = item.get("condition", "")
    title = item.get("title", "")[:120]
    link = item.get("itemWebUrl", "")
    msg = f"${price}{ship} | {buy} | {cond}\n{title}"
    http(f"https://ntfy.sh/{topic}", data=msg.encode("utf-8"), method="POST", headers={
        "Title": f"New {kind} on eBay",
        "Click": link,
        "Priority": "high",
        "Tags": "rotating_light",
    })


def main():
    cid = os.environ.get("EBAY_CLIENT_ID", "").strip()
    secret = os.environ.get("EBAY_CLIENT_SECRET", "").strip()
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not (cid and secret and topic):
        sys.exit("Missing EBAY_CLIENT_ID, EBAY_CLIENT_SECRET or NTFY_TOPIC")

    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else []
    # Searches that already ran before are stored in seen.json as "search:<query>"
    started = {s[7:] for s in seen if s.startswith("search:")}
    seen = [s for s in seen if not s.startswith("search:")]
    seen_set = set(seen)
    # Upgrading from the J97-only bot: its two searches already ran before.
    if seen and not started:
        started = {"carhartt j97", "j97 detroit jacket"}

    token = get_token(cid, secret)
    to_alert = {}
    for q in SEARCHES:
        new_search = q not in started
        results = search(token, q)
        for item in results:
            iid = item.get("itemId")
            if not iid:
                continue
            if iid not in seen_set and not new_search:
                kind = kind_of(item)
                if kind:
                    to_alert[iid] = (item, kind)
            seen_set.add(iid)
            seen.append(iid)
        if new_search:
            # First time running this search: just remember what's already listed.
            print(f'New search "{q}": remembered {len(results)} existing listings, no alerts.')
            started.add(q)

    for item, kind in to_alert.values():
        notify(topic, item, kind)
        print(f"Alerted ({kind}):", item.get("title"))
    print(f"Done. {len(to_alert)} new alert(s).")

    seen = list(dict.fromkeys(seen))[-MAX_SEEN:]
    seen += [f"search:{q}" for q in sorted(started)]
    SEEN_FILE.write_text(json.dumps(seen))


if __name__ == "__main__":
    main()
