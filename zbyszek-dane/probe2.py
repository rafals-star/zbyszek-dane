#!/usr/bin/env python3
"""Zbyszek: ktory dom aukcyjny z API odpowiada temu, co widzisz w grze?

    py probe2.py            (zmienne BLIZZ_CLIENT_ID i BLIZZ_CLIENT_SECRET jak poprzednio)

Dla kazdego domu Hordy wypisuje Mageweave Cloth: laczna liczbe sztuk i 8 najtanszych
progow cenowych (cena za sztuke, suma sztuk w tej cenie), tak jak pokazuje to okno gry.
Najlepiej uruchomic kilka minut po pelnej godzinie i od razu porownac z gra.
"""
import os
import sys
import urllib.error

import probe

ITEM = int(os.environ.get("ZB_ITEM", "4338"))
HOUSES = [int(x) for x in os.environ.get("ZB_HOUSES", "113,114,115,120,124").split(",")]


def ladder(auctions, item):
    tiers = {}
    for a in auctions:
        if probe.item_id(a) == item and a.get("unit_price"):
            tiers[a["unit_price"]] = tiers.get(a["unit_price"], 0) + (a.get("quantity") or 0)
    return sorted(tiers.items())


def run(client_id, secret, opener=probe.urllib.request.urlopen):
    token = probe.get_token(client_id, secret, opener)
    out = [f"Przedmiot {ITEM}, ruleset {probe.RULESET}, {probe.NAMESPACE}"]
    for house in HOUSES:
        try:
            payload, headers = probe.api_get(
                f"/data/wow/ruleset/{probe.RULESET}/auctions/{house}/commodities", token, opener)
        except urllib.error.HTTPError as e:
            out.append(f"Dom {house}: blad HTTP {e.code}")
            continue
        auctions = payload.get("auctions") or []
        tiers = ladder(auctions, ITEM)
        total = sum(q for _, q in tiers)
        modified = headers.get("Last-Modified") or headers.get("last-modified")
        out.append(f"Dom {house}: {len(auctions)} ofert towarow, migawka {modified}")
        out.append(f"  sztuk razem: {total}, progow cenowych: {len(tiers)}")
        for price, qty in tiers[:8]:
            out.append(f"    {probe.money(price)}  x {qty}")
    return out


if __name__ == "__main__":
    cid, secret = os.environ.get("BLIZZ_CLIENT_ID"), os.environ.get("BLIZZ_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("Ustaw zmienne BLIZZ_CLIENT_ID i BLIZZ_CLIENT_SECRET.")
    try:
        print("\n".join(run(cid, secret)))
    except urllib.error.HTTPError as e:
        sys.exit(f"Blad HTTP {e.code} dla {e.url.split('?')[0]}")
