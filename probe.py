#!/usr/bin/env python3
"""Zbyszek: test polaczenia z API Blizzarda (aukcje WoW Forever).

Uruchomienie (PowerShell):
    $env:BLIZZ_CLIENT_ID = "..."
    $env:BLIZZ_CLIENT_SECRET = "..."
    python probe.py

Skrypt niczego nie zmienia. Pobiera token, liste domow aukcyjnych i jedna migawke
domu Hordy PvP w EU, wypisuje podsumowanie i zapisuje probki do pliku probe_wynik.json.
Wymaga tylko Pythona 3.8+, bez dodatkowych bibliotek.
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

REGION = os.environ.get("ZB_REGION", "eu")
RULESET = int(os.environ.get("ZB_RULESET", "1"))      # 1 = PvP
HOUSE = int(os.environ.get("ZB_HOUSE", "113"))        # 113 = Horde PVP
NAMESPACE = f"dynamic-forever-{REGION}"
API = f"https://{REGION}.api.blizzard.com"
TOKEN_URL = "https://oauth.battle.net/token"
MAGEWEAVE = 4338


def http(url, headers=None, data=None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with opener(req, timeout=120) as resp:
        return resp.status, dict(resp.headers), resp.read()


def get_token(client_id, secret, opener=urllib.request.urlopen):
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    _, _, body = http(TOKEN_URL, {"Authorization": "Basic " + basic,
                                  "Content-Type": "application/x-www-form-urlencoded"},
                      b"grant_type=client_credentials", opener)
    return json.loads(body)["access_token"]


def api_get(path, token, opener=urllib.request.urlopen):
    query = urllib.parse.urlencode({"namespace": NAMESPACE, "locale": "en_GB"})
    status, headers, body = http(f"{API}{path}?{query}", {"Authorization": "Bearer " + token}, None, opener)
    return json.loads(body), headers


def item_id(auction):
    """Pole 'item' bywa liczba albo obiektem {id: ...}."""
    item = auction.get("item")
    if isinstance(item, dict):
        return item.get("id")
    return item


def unit_price(auction):
    """Cena za sztuke: towary maja unit_price, przedmioty buyout (za caly wpis)."""
    if auction.get("unit_price") is not None:
        return auction["unit_price"]
    buyout = auction.get("buyout")
    if buyout:
        return buyout / max(1, auction.get("quantity") or 1)
    return None


def money(copper):
    copper = int(copper)
    return f"{copper // 10000}g {copper % 10000 // 100}s {copper % 100}c"


def summarize(name, payload, headers):
    auctions = payload.get("auctions") or []
    lines = [f"{name}: {len(auctions)} wpisow, klucze odpowiedzi: {sorted(payload.keys())}",
             f"  Last-Modified: {headers.get('Last-Modified') or headers.get('last-modified')}"]
    if auctions:
        lines.append(f"  przykladowy wpis: {json.dumps(auctions[0])[:300]}")
    return lines, auctions


def run(client_id, secret, opener=urllib.request.urlopen, out_path="probe_wynik.json"):
    report, sample = [], {}
    token = get_token(client_id, secret, opener)
    report.append("Token: OK")

    index, _ = api_get(f"/data/wow/ruleset/{RULESET}/auctions/", token, opener)
    houses = index.get("auctions") or []
    report.append(f"Domy aukcyjne w rulesecie {RULESET} ({NAMESPACE}): {len(houses)}")
    for h in houses:
        mark = "  <-- Twoj" if h.get("id") == HOUSE else ""
        report.append(f"  {h.get('id')}: {h.get('name')}{mark}")
    sample["index"] = index

    items, headers = api_get(f"/data/wow/ruleset/{RULESET}/auctions/{HOUSE}", token, opener)
    lines, item_auctions = summarize("Przedmioty", items, headers)
    report += lines
    sample["items_first"] = item_auctions[:5]

    comm, headers = api_get(f"/data/wow/ruleset/{RULESET}/auctions/{HOUSE}/commodities", token, opener)
    lines, comm_auctions = summarize("Towary", comm, headers)
    report += lines
    sample["commodities_first"] = comm_auctions[:5]

    cloth = sorted((a for a in comm_auctions if item_id(a) == MAGEWEAVE and unit_price(a) is not None),
                   key=unit_price)
    if not cloth:
        cloth = sorted((a for a in item_auctions if item_id(a) == MAGEWEAVE and unit_price(a) is not None),
                       key=unit_price)
    total = sum(a.get("quantity") or 0 for a in cloth)
    report.append(f"Mageweave Cloth (id {MAGEWEAVE}): {len(cloth)} ofert, {total} sztuk")
    for a in cloth[:5]:
        report.append(f"  {money(unit_price(a))} za sztuke x {a.get('quantity')}  (czas: {a.get('time_left')})")
    report.append("Porownaj 5 najtanszych cen z tym, co widzisz w grze u aukcjonera Hordy.")
    sample["mageweave_cheapest"] = cloth[:10]

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(sample, f, indent=1)
    report.append(f"Probki zapisane w {out_path} (bez sekretu, mozna wyslac).")
    return report


def main():
    cid, secret = os.environ.get("BLIZZ_CLIENT_ID"), os.environ.get("BLIZZ_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("Ustaw zmienne BLIZZ_CLIENT_ID i BLIZZ_CLIENT_SECRET (instrukcja na gorze pliku).")
    try:
        print("\n".join(run(cid, secret)))
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        sys.exit(f"Blad HTTP {e.code} dla {e.url.split('?')[0]}\n{body}\n"
                 "401: zly Client ID lub Secret. 403/404: inny adres albo przestrzen nazw niz zakladam; wyslij mi ten komunikat.")
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Blad: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
