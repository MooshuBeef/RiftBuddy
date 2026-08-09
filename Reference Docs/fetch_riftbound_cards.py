"""
Riftbound Card Data Fetcher (v2 — fixed)
=========================================
Fetches all card data from the official Riftbound card gallery API.
No authentication required. Auto-detects the current Next.js build ID.

Usage:
    python fetch_riftbound_cards.py                  # Save to cards.json
    python fetch_riftbound_cards.py -o my_cards.json # Custom output file
    python fetch_riftbound_cards.py --csv            # Also save as CSV
    python fetch_riftbound_cards.py --set UNL        # Filter by set (OGN, SFD, UNL...)
    python fetch_riftbound_cards.py --type Spell     # Filter by card type
    python fetch_riftbound_cards.py --rarity Rare    # Filter by rarity

Requirements:
    pip install requests
"""

import argparse
import csv
import json
import re
import sys
import time

import requests

BASE_URL = "https://riftbound.leagueoflegends.com"
# The paginated publishing API — no build ID needed, always current
PUBLISH_API = "https://riftbound.leagueoflegends.com/publishing-content/v2.0/public/channel/riftbound_website/list/riftbound_gallery_cards"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json",
}


# ── Data fetching ────────────────────────────────────────────────────────────

def fetch_all_cards_from_api() -> list[dict]:
    """
    Fetch all cards using the paginated publishing API.
    Returns 200 cards per page; iterates until all are collected.
    """
    all_cards = []
    page_size = 200
    offset = 0

    while True:
        url = f"{PUBLISH_API}?locale=en_US&from={offset}&limit={page_size}"
        print(f"  Fetching page (offset={offset})... ", end="", flush=True)

        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        # Cards live under data.content or data.items depending on endpoint version
        items = (
            data.get("content")
            or data.get("items")
            or data.get("cards")
            or []
        )

        if not items:
            print("no items returned, stopping.")
            break

        all_cards.extend(items)
        total = data.get("metadata", {}).get("totalItems", 0)
        print(f"got {len(items)} (total so far: {len(all_cards)} / {total})")

        if len(all_cards) >= total or len(items) < page_size:
            break

        offset += page_size
        time.sleep(0.3)  # be polite

    return all_cards


def fetch_cards_from_next_json() -> list[dict]:
    """
    Fallback: fetch cards from the Next.js SSR JSON endpoint.
    The first page (950 cards) is baked into the page props.
    """
    print("Fetching page to find build ID...")
    resp = requests.get(f"{BASE_URL}/en-us/card-gallery", headers={
        **HEADERS, "Accept": "text/html"
    }, timeout=15)
    resp.raise_for_status()

    match = re.search(r'"buildId"\s*:\s*"([^"]+)"', resp.text)
    if not match:
        raise RuntimeError("Could not find Next.js buildId in page HTML.")
    build_id = match.group(1)
    print(f"  Build ID: {build_id}")

    url = f"{BASE_URL}/_next/data/{build_id}/en-us/card-gallery.json"
    print(f"  Fetching: {url}")
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    blade = data["pageProps"]["page"]["blades"][2]  # riftboundCardGallery blade
    return blade["cards"]["items"]


# ── Card simplification ──────────────────────────────────────────────────────

def simplify_card(card: dict) -> dict:
    """Flatten the nested card object into a clean, app-friendly dict."""

    # Domains
    domains = [d["label"] for d in card.get("domain", {}).get("values", [])]
    domain_ids = [d["id"] for d in card.get("domain", {}).get("values", [])]

    # Card types
    types = [t["label"] for t in card.get("cardType", {}).get("type", [])]
    type_ids = [t["id"] for t in card.get("cardType", {}).get("type", [])]

    # Tags
    tags_obj = card.get("tags")
    if isinstance(tags_obj, dict):
        tags = [t["label"] for t in tags_obj.get("values", [])]
    else:
        tags = []

    # Subtypes
    subtype_obj = card.get("subtype")
    if isinstance(subtype_obj, dict):
        subtypes = [s["label"] for s in subtype_obj.get("values", [])]
    else:
        subtypes = []

    # Stats (unit cards)
    stats = card.get("stats") or {}

    # Energy: can be int directly or nested {"value": {"id": 2}}
    energy_raw = card.get("energy")
    if isinstance(energy_raw, dict):
        energy = energy_raw.get("value", {}).get("id")
    else:
        energy = energy_raw

    # Ability text: can be string or {"richText": {"body": "<html>"}}
    ability_raw = card.get("text") or card.get("abilityText") or ""
    if isinstance(ability_raw, dict):
        rich = ability_raw.get("richText", {})
        ability_html = rich.get("body", "")
        # Strip basic HTML tags for plain text version
        import re as _re
        ability_text = _re.sub(r"<[^>]+>", " ", ability_html).strip()
        ability_text = _re.sub(r"\s+", " ", ability_text)
    else:
        ability_text = ability_raw
        ability_html = ""
    if not ability_text:
        ability_text = card.get("cardImage", {}).get("accessibilityText", "")

    # Illustrator: can be string or {"values": [{"label": "..."}]}
    illustrator_raw = card.get("illustrator", "")
    if isinstance(illustrator_raw, dict):
        illustrator = "; ".join(v["label"] for v in illustrator_raw.get("values", []))
    else:
        illustrator = illustrator_raw

    # Might/power/health can also be nested
    def unwrap_stat(val):
        if isinstance(val, dict):
            return val.get("value", {}).get("id") or val.get("value")
        return val

    return {
        "id": card.get("id", ""),
        "name": card.get("name", ""),
        "collector_number": card.get("collectorNumber"),
        "public_code": card.get("publicCode", ""),
        "set": card.get("set", {}).get("value", {}).get("id", ""),
        "set_name": card.get("set", {}).get("value", {}).get("label", ""),
        "type": types[0] if types else "",
        "type_id": type_ids[0] if type_ids else "",
        "types": types,
        "subtypes": subtypes,
        "rarity": card.get("rarity", {}).get("value", {}).get("label", ""),
        "rarity_id": card.get("rarity", {}).get("value", {}).get("id", ""),
        "domains": domains,
        "domain_ids": domain_ids,
        "energy": energy,
        "might": unwrap_stat(stats.get("might") or card.get("might")),
        "power": unwrap_stat(stats.get("power") or card.get("power")),
        "health": unwrap_stat(stats.get("health") or card.get("health")),
        "tags": tags,
        "ability_text": ability_text,
        "ability_html": ability_html,
        "illustrator": illustrator,
        "orientation": card.get("orientation", "portrait"),
        "image_url": card.get("cardImage", {}).get("url", ""),
    }


# ── Output ───────────────────────────────────────────────────────────────────

def save_json(cards, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cards, f, indent=2, ensure_ascii=False)
    print(f"  Saved {len(cards)} cards → {path}")


def save_csv(cards, path):
    if not cards:
        return
    flat = []
    for c in cards:
        row = dict(c)
        row["domains"] = "; ".join(c.get("domains") or [])
        row["types"] = "; ".join(c.get("types") or [])
        row["subtypes"] = "; ".join(c.get("subtypes") or [])
        row["tags"] = "; ".join(c.get("tags") or [])
        row.pop("domain_ids", None)
        flat.append(row)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=flat[0].keys())
        writer.writeheader()
        writer.writerows(flat)
    print(f"  Saved {len(flat)} cards → {path}")


def print_summary(cards):
    from collections import Counter
    print(f"\n{'─'*50}")
    print(f"  Total cards : {len(cards)}")
    sets = Counter(f"{c['set_name']} ({c['set']})" for c in cards)
    print("  By set:")
    for s, n in sorted(sets.items()):
        print(f"    {s:<35} {n}")
    types = Counter(c["type"] for c in cards if c["type"])
    print("  By type:")
    for t, n in sorted(types.items()):
        print(f"    {t:<35} {n}")
    rarities = Counter(c["rarity"] for c in cards if c["rarity"])
    print("  By rarity:")
    for r, n in sorted(rarities.items()):
        print(f"    {r:<35} {n}")
    print(f"{'─'*50}\n")


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Fetch all Riftbound card data.")
    parser.add_argument("-o", "--output", default="cards.json")
    parser.add_argument("--csv", action="store_true", help="Also save a CSV")
    parser.add_argument("--set", help="Filter by set ID, e.g. OGN, SFD, UNL")
    parser.add_argument("--type", help="Filter by card type, e.g. Unit, Spell, Gear")
    parser.add_argument("--rarity", help="Filter by rarity, e.g. Common, Rare, Epic")
    parser.add_argument("--raw", action="store_true", help="Save raw unsimplified JSON")
    args = parser.parse_args()

    try:
        # Try the dedicated publishing API first (always up-to-date, paginated)
        print("Fetching cards from publishing API...")
        try:
            raw_cards = fetch_all_cards_from_api()
        except Exception as e:
            print(f"  Publishing API failed ({e}), falling back to Next.js endpoint...")
            raw_cards = fetch_cards_from_next_json()

        print(f"\nFetched {len(raw_cards)} raw cards.")

        if args.raw:
            raw_path = args.output.replace(".json", "_raw.json")
            save_json(raw_cards, raw_path)
            return

        print("Simplifying...")
        cards = [simplify_card(c) for c in raw_cards]

        if args.set:
            cards = [c for c in cards if c["set"].upper() == args.set.upper()]
            print(f"  Filtered to set '{args.set}': {len(cards)} cards")
        if args.type:
            cards = [c for c in cards if c["type"].lower() == args.type.lower()]
            print(f"  Filtered to type '{args.type}': {len(cards)} cards")
        if args.rarity:
            cards = [c for c in cards if c["rarity"].lower() == args.rarity.lower()]
            print(f"  Filtered to rarity '{args.rarity}': {len(cards)} cards")

        print("\nSaving...")
        save_json(cards, args.output)
        if args.csv:
            save_csv(cards, args.output.replace(".json", ".csv"))

        print_summary(cards)
        print("Done!")

    except Exception as e:
        print(f"\nError: {e}")
        import traceback; traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
