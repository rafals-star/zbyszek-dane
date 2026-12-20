#!/usr/bin/env python3
"""Zbyszek: kolektor cen z aukcji WoW Forever (API Blizzarda).

Co godzine pobiera migawke jednego domu aukcyjnego i dopisuje do data/RRRR-MM-DD.csv
jeden wiersz na towar: cena minimalna, wartosc rynkowa, liczba sztuk i ofert oraz
szacowana sprzedaz od poprzedniej migawki. Tylko biblioteka standardowa Pythona.

Zmienne srodowiskowe: BLIZZ_CLIENT_ID, BLIZZ_CLIENT_SECRET (wymagane),
ZB_REGION (eu), ZB_RULESET (1 = PvP), ZB_HOUSE (113 = Horda PvP).
"""
import base64
import csv
import email.utils
import gzip
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

REGION = os.environ.get("ZB_REGION", "eu")
RULESET = int(os.environ.get("ZB_RULESET", "1"))
HOUSE = int(os.environ.get("ZB_HOUSE", "113"))
NAMESPACE = f"dynamic-forever-{REGION}"
API = f"https://{REGION}.api.blizzard.com"
TOKEN_URL = "https://oauth.battle.net/token"
DATA_DIR = "data"
STATE_PATH = os.path.join("state", "prev.json.gz")
# posted: sztuki w nowych aukcjach od poprzedniej migawki, newl: liczba nowych aukcji.
# To miara, jak czesto dany towar jest wystawiany (wazne przy wyborze towaru na przynete).
# relist: sztuki z "sold", ktore najpewniej nie zostaly sprzedane, tylko wycofane i wystawione
# ponownie (podcinanie o 1 miedziak). Prawdziwa sprzedaz to w przyblizeniu sold - relist.
FIELDS = ["ts", "item", "min", "market", "units", "listings", "sold", "posted", "newl", "relist"]
# Znikniecie aukcji z takim czasem do konca to raczej sprzedaz niz wygasniecie.
NOT_EXPIRING = {"MEDIUM", "LONG", "VERY_LONG"}


def http(url, headers=None, data=None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with opener(req, timeout=180) as resp:
        return dict(resp.headers), resp.read()


def get_token(client_id, secret, opener=urllib.request.urlopen):
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    _, body = http(TOKEN_URL, {"Authorization": "Basic " + basic,
                               "Content-Type": "application/x-www-form-urlencoded"},
                   b"grant_type=client_credentials", opener)
    return json.loads(body)["access_token"]


def api_get(path, token, opener=urllib.request.urlopen):
    query = urllib.parse.urlencode({"namespace": NAMESPACE, "locale": "en_GB"})
    headers, body = http(f"{API}{path}?{query}", {"Authorization": "Bearer " + token}, None, opener)
    modified = headers.get("Last-Modified") or headers.get("last-modified")
    return json.loads(body), modified


def item_id(auction):
    item = auction.get("item")
    return item.get("id") if isinstance(item, dict) else item


def market_value(tiers):
    """Wartosc rynkowa z listy (cena za sztuke, ilosc): srednia wazona z najtanszych 15% sztuk.

    Pojedyncza przyneta (1 sztuka za grosze) prawie jej nie rusza, bo liczy sie waga ilosci.
    Uwaga: przy towarach, gdzie wiekszosc podazy to zawyzona "sciana", ta wartosc jest
    zawyzona. Dlatego addon do wyceny odsprzedazy bierze typowa NAJNIZSZA cene (ml).
    """
    tiers = sorted((p, q) for p, q in tiers if p and p > 0 and q and q > 0)
    total = sum(q for _, q in tiers)
    if total == 0:
        return 0
    need = max(1, int(total * 0.15 + 0.5))
    taken, cost = 0, 0
    for p, q in tiers:
        n = min(q, need - taken)
        cost += n * p
        taken += n
        if taken >= need:
            break
    return int(cost / taken + 0.5)


def summarize(auctions):
    """{item: {min, market, units, listings}} z listy aukcji towarow."""
    by_item = {}
    for a in auctions:
        iid, price, qty = item_id(a), a.get("unit_price"), a.get("quantity") or 0
        if iid is None or not price or qty <= 0:
            continue
        by_item.setdefault(iid, []).append((price, qty))
    out = {}
    for iid, tiers in by_item.items():
        out[iid] = {
            "min": min(p for p, _ in tiers),
            "market": market_value(tiers),
            "units": sum(q for _, q in tiers),
            "listings": len(tiers),
        }
    return out


def snapshot_state(auctions):
    """Stan do porownania z nastepna migawka:
    id aukcji -> [przedmiot, ilosc, czy moze wygasnac, cena za sztuke]."""
    state = {}
    for a in auctions:
        iid, qty = item_id(a), a.get("quantity") or 0
        if a.get("id") is None or iid is None or qty <= 0:
            continue
        state[str(a["id"])] = [iid, qty, 0 if a.get("time_left") in NOT_EXPIRING else 1,
                               a.get("unit_price") or 0]
    return state


def estimate_sold(prev, cur):
    """Sztuki sprzedane miedzy migawkami, na przedmiot. Przyblizenie: anulowana aukcja
    wyglada tak samo jak sprzedana (to poprawia estimate_relist)."""
    sold = {}
    for aid, entry in prev.items():
        iid, qty, expiring = entry[0], entry[1], entry[2]
        now = cur.get(aid)
        if now is None:
            if not expiring:
                sold[iid] = sold.get(iid, 0) + qty
        elif now[1] < qty:
            sold[iid] = sold.get(iid, 0) + (qty - now[1])
    return sold


def estimate_relist(prev, cur):
    """Sztuki, ktore zniknely z aukcji, ale najpewniej wrocily jako nowa oferta: ta sama
    ilosc tego samego towaru, wystawiona w tej samej migawce za cene nie wyzsza (tak wyglada
    wycofanie i podciecie o 1 miedziak). Kazda nowa oferta paruje sie z co najwyzej jedna
    zniknieta. Gdy poprzedni stan nie ma cen (stary format), zwraca None: nie da sie ocenic."""
    if any(len(e) < 4 for e in prev.values()):
        return None
    pool = {}
    for aid, e in cur.items():
        if aid not in prev:
            pool.setdefault((e[0], e[1]), []).append(e[3])
    for prices in pool.values():
        prices.sort()
    relist = {}
    gone = [e for aid, e in prev.items() if aid not in cur and not e[2]]
    # najpierw drozsze zniknięte oferty: maja najwiecej pasujacych (tanszych) nowych
    for iid, qty, _, price in sorted(gone, key=lambda e: -e[3]):
        prices = pool.get((iid, qty))
        if not prices:
            continue
        # najdrozsza nowa oferta nie drozsza od znikajacej
        pick = None
        for k in range(len(prices) - 1, -1, -1):
            if prices[k] <= price:
                pick = k
                break
        if pick is None:
            continue
        prices.pop(pick)
        relist[iid] = relist.get(iid, 0) + qty
    return relist


def estimate_posted(prev, cur):
    """Nowe aukcje od poprzedniej migawki: {item: [sztuki, liczba aukcji]}."""
    posted = {}
    for aid, e in cur.items():
        iid, qty = e[0], e[1]
        if aid not in prev:
            entry = posted.setdefault(iid, [0, 0])
            entry[0] += qty
            entry[1] += 1
    return posted


def load_state(path=STATE_PATH):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state, path=STATE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(state, f, separators=(",", ":"))


def parse_modified(value):
    try:
        return int(email.utils.parsedate_to_datetime(value).timestamp())
    except (TypeError, ValueError):
        return int(datetime.now(timezone.utc).timestamp())


def append_rows(ts, summary, sold, data_dir=DATA_DIR, posted=None, relist=None):
    os.makedirs(data_dir, exist_ok=True)
    day = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
    path = os.path.join(data_dir, day + ".csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(FIELDS)
        for iid in sorted(summary):
            s = summary[iid]
            row = [ts, iid, s["min"], s["market"], s["units"], s["listings"], sold.get(iid, 0)]
            if posted is not None:
                p = posted.get(iid, (0, 0))
                row += [p[0], p[1]]
                row.append(relist.get(iid, 0) if relist is not None else "")
            w.writerow(row)
    return path


def run(client_id, secret, opener=urllib.request.urlopen, data_dir=DATA_DIR, state_path=STATE_PATH):
    token = get_token(client_id, secret, opener)
    payload, modified = api_get(f"/data/wow/ruleset/{RULESET}/auctions/{HOUSE}/commodities", token, opener)
    auctions = payload.get("auctions") or []
    state = load_state(state_path)
    if modified and state.get("modified") == modified:
        return f"Bez zmian od {modified}, nic nie zapisano."
    if not auctions:
        return "API zwrocilo pusta liste towarow, nic nie zapisano."
    ts = parse_modified(modified)
    summary = summarize(auctions)
    cur = snapshot_state(auctions)
    prev = state.get("auctions") or {}
    # sprzedaz liczymy tylko, gdy poprzednia migawka jest sprzed najwyzej 3 godzin
    fresh = prev and state.get("ts") and ts - state["ts"] <= 3 * 3600
    sold = estimate_sold(prev, cur) if fresh else {}
    posted = estimate_posted(prev, cur) if fresh else None
    relist = estimate_relist(prev, cur) if fresh else None
    path = append_rows(ts, summary, sold, data_dir, posted, relist)
    save_state({"modified": modified, "ts": ts, "auctions": cur}, state_path)
    return (f"Zapisano {len(summary)} towarow ({len(auctions)} ofert) do {path}, migawka {modified}; "
            f"sprzedaz {'policzona' if fresh else 'pominieta (brak swiezej poprzedniej migawki)'}.")


def main():
    cid, secret = os.environ.get("BLIZZ_CLIENT_ID"), os.environ.get("BLIZZ_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("Brak BLIZZ_CLIENT_ID / BLIZZ_CLIENT_SECRET.")
    try:
        print(run(cid, secret))
    except urllib.error.HTTPError as e:
        sys.exit(f"Blad HTTP {e.code} dla {e.url.split('?')[0]}: {e.read()[:300].decode('utf-8', 'replace')}")
    # hotfixy Blizzarda (data/meta/hotfixes.json): po zapisaniu cen, a blad tutaj niczego nie psuje
    try:
        import hotfixes
        hotfixes.main()
    except Exception as e:  # noqa: BLE001
        print(f"Hotfixy pominiete: {e}")


if __name__ == "__main__":
    main()
