#!/usr/bin/env python3
"""Zbyszek: z plikow data/*.csv buduje plik Dane.lua dla addonu.

    py build_addon.py --out "C:\\...\\Interface\\AddOns\\Zbyszek\\Dane.lua"

Dla kazdego towaru liczy: aktualna cene, mediane z 7 dni, szacowana sprzedaz na dzien
oraz profil godzinowy (o ktorej godzinie UTC cena jest zwykle najnizsza i najwyzsza).
Godziny sa w UTC; addon sam przelicza je na czas Twojego komputera.
"""
import argparse
import calendar
import csv
import json
import glob
import os
import statistics
import time

MIN_DAYS_PER_HOUR = 3      # ile roznych dni musi miec godzina, zeby trafic do profilu
MIN_HOURS_IN_PROFILE = 12  # ile godzin doby musi byc pokrytych, zeby podac pory dnia
LR_MIN_SAMPLES = 12        # ile pomiarow z ostatniej doby, zeby podac lr

# Mapa godzin tygodnia: 168 znakow, pole = dzien tygodnia UTC (pon = 0) * 24 + godzina UTC.
# Znak mowi, o ile procent cena w tym polu odbiega od sredniej towaru: '.' = brak pomiaru,
# HW_ALPHABET[17] = srednia, kazdy krok to 1 procent, zakres od -17 do +17 procent.
HW_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxy"
HW_MID = 17
HW_MIN_CELLS = 6           # ile pol musi miec pomiar, zeby mapa trafila do pliku
HW_MARKET_MIN_UNITS = 300  # towary liczone do mapy calego rynku


def hour_week(samples, now, days=28):
    """Zwraca (lista 168 wartosci wzglednych albo None, liczba pol z pomiarem)."""
    cells = {}
    for s in samples:
        if s[0] < now - days * 86400 or s[2] <= 0:
            continue
        tm = time.gmtime(s[0])
        cells.setdefault(tm.tm_wday * 24 + tm.tm_hour, []).append(s[2])
    if not cells:
        return None, 0
    means = {k: statistics.mean(v) for k, v in cells.items()}
    base = statistics.mean(means.values())
    if base <= 0:
        return None, 0
    return [means[k] / base if k in means else None for k in range(168)], len(means)


def encode_hw(rel):
    out = []
    for v in rel:
        if v is None:
            out.append(".")
        else:
            step = int(round((v - 1) * 100))
            out.append(HW_ALPHABET[max(0, min(len(HW_ALPHABET) - 1, HW_MID + step))])
    return "".join(out)


def load(data_dir, days):
    """Wiersze: ts, item, min, market, units, listings, sold[, posted, newl[, relist]].
    Czytane po pozycji, bo starsze pliki nie maja ostatnich kolumn."""
    files = sorted(glob.glob(os.path.join(data_dir, "*.csv")))[-days:]
    rows = {}
    for path in files:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.reader(f):
                if len(r) < 7 or r[0] == "ts":
                    continue
                try:
                    posted = int(r[7]) if len(r) > 8 and r[7] != "" else None
                    newl = int(r[8]) if len(r) > 8 and r[8] != "" else None
                    relist = int(r[9]) if len(r) > 9 and r[9] != "" else None
                    rows.setdefault(int(r[1]), []).append(
                        (int(r[0]), int(r[2]), int(r[3]), int(r[4]), int(r[6] or 0), posted, newl, relist))
                except ValueError:
                    continue
    return rows, len(files)


def analyse(samples, now):
    samples.sort()
    ts, low, market, units = samples[-1][:4]
    week = [s for s in samples if s[0] >= now - 7 * 86400]
    out = {"m": market, "lo": low, "u": units, "t": ts, "n": len(samples),
           "med": int(statistics.median(s[2] for s in week)) if week else market,
           # typowa najnizsza cena: mediana najnizszych cen z 7 dni (odporna na przynety i "sciany")
           "ml": int(statistics.median(s[1] for s in week)) if week else low}
    # typowa najnizsza cena z ostatniej doby: szybciej lapie zmiane rynku (np. po hotfixie)
    day = [s for s in samples if s[0] >= now - 86400]
    if len(day) >= LR_MIN_SAMPLES:
        out["lr"] = int(statistics.median(s[1] for s in day))
    span = (week[-1][0] - week[0][0]) / 86400 if len(week) > 1 else 0
    if span >= 0.5:
        raw = round(sum(s[4] for s in week) / span, 1)
        out["s"] = raw                                          # sprzedaz na dzien
        # ostrozniej: bez sztuk wycofanych i wystawionych ponownie (kolumna relist). Liczone
        # tylko z pomiarow, ktore te kolumne maja, i tylko gdy pokrywaja co najmniej pol doby.
        clean = [s for s in week if s[7] is not None]
        cspan = (clean[-1][0] - clean[0][0]) / 86400 if len(clean) > 1 else 0
        if cspan >= 0.5:
            out["s"] = round(sum(max(0, s[4] - s[7]) for s in clean) / cspan, 1)
            out["sx"] = round(sum(s[4] for s in clean) / cspan, 1)   # surowo, z przestawieniami
    # jak czesto towar jest wystawiany: nowe aukcje i nowe sztuki na godzine pomiaru
    flow = [s for s in week if s[5] is not None]
    if len(flow) >= 3:
        out["pl"] = round(sum(s[6] or 0 for s in flow) / len(flow), 1)   # nowych aukcji na godzine
        out["p"] = round(sum(s[5] for s in flow) / len(flow), 1)        # nowych sztuk na godzine
    # profil godzinowy: srednia cena w danej godzinie wzgledem sredniej z calego okresu
    recent = [s for s in samples if s[0] >= now - 14 * 86400]
    by_hour = {}
    for s in recent:
        tm = time.gmtime(s[0])
        by_hour.setdefault(tm.tm_hour, {}).setdefault(tm.tm_yday, []).append(s[2])
    means = {}
    for hour, days in by_hour.items():
        if len(days) >= MIN_DAYS_PER_HOUR:
            means[hour] = statistics.mean(statistics.mean(v) for v in days.values())
    if len(means) >= MIN_HOURS_IN_PROFILE:
        base = statistics.mean(means.values())
        if base > 0:
            sell = max(means, key=means.get)
            buy = min(means, key=means.get)
            out.update({"sh": sell, "bh": buy, "hi": round(means[sell] / base, 3), "lw": round(means[buy] / base, 3)})
    rel, filled = hour_week(samples, now)
    if rel and filled >= HW_MIN_CELLS:
        out["_rel"] = rel
        out["hw"] = '"' + encode_hw(rel) + '"'
    return out


HOTFIX_PATH = os.path.join("data", "meta", "hotfixes.json")
HOTFIX_PER_ITEM = 2         # ile hotfixow najwyzej na towar (najpierw te, w ktorych padla nazwa)
HOTFIX_TEXT_MAX = 170       # dlugosc tekstu w tooltipie
HOTFIX_MIN_SAMPLES = 6      # ile pomiarow w oknie, zeby podac cene przed/po


def lua_str(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ") + '"'


def hotfix_table(rows, items, path=None):
    """{item: [ {d, t, k, b, a}, ... ]}: hotfixy dotyczace towaru i cena przed/po.
    b: mediana najnizszych cen z 2 dni przed dniem hotfixu, a: z dni 1-3 po nim."""
    try:
        with open(path or HOTFIX_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for sid, entries in (data.get("items") or {}).items():
        iid = int(sid)
        if iid not in items:
            continue
        entries = sorted(entries, key=lambda e: (e.get("kind") != "name", e["date"]), reverse=False)
        named = [e for e in entries if e.get("kind") == "name"]
        named.sort(key=lambda e: e["date"], reverse=True)
        cat = [e for e in entries if e.get("kind") != "name"]
        cat.sort(key=lambda e: e["date"], reverse=True)
        chosen, seen = [], set()
        for e in named + cat:
            key = (e["date"], e.get("kind"))
            if key in seen and e.get("kind") != "name":
                continue   # kilka wpisow o ziolach z jednego dnia: wystarczy jeden
            seen.add(key)
            chosen.append(e)
            if len(chosen) >= HOTFIX_PER_ITEM:
                break
        samples = rows.get(iid, [])
        res = []
        for e in chosen:
            day = calendar.timegm(time.strptime(e["date"], "%Y-%m-%d"))
            before = [s[1] for s in samples if day - 2 * 86400 <= s[0] < day and s[1] > 0]
            after = [s[1] for s in samples if day + 86400 <= s[0] < day + 4 * 86400 and s[1] > 0]
            text = e["text"] if len(e["text"]) <= HOTFIX_TEXT_MAX else e["text"][:HOTFIX_TEXT_MAX - 3].rstrip() + "..."
            h = {"d": e["date"], "t": text, "k": 1 if e.get("kind") == "name" else 0}
            if len(before) >= HOTFIX_MIN_SAMPLES:
                h["b"] = int(statistics.median(before))
            if len(after) >= HOTFIX_MIN_SAMPLES:
                h["a"] = int(statistics.median(after))
            res.append(h)
        if res:
            out[iid] = res
    return out


def to_lua(items, meta, hotfix=None):
    lines = ["-- Plik wygenerowany przez build_addon.py. Nie edytuj recznie.",
             "ZbyszekData = {",
             f"  generated = {meta['generated']}, house = {meta['house']}, days = {meta['days']}, "
             f"snapshots = {meta['snapshots']},",
             "  -- hw: mapa godzin tygodnia (168 znakow, opis w build_addon.py); market_hw: to samo dla calego rynku,",
             "  -- market_hwn: ile towarow zlozylo sie na dane pole (cyfra, 9 = dziewiec lub wiecej)",
             f"  market_hw = \"{meta.get('market_hw', '')}\", market_hwn = \"{meta.get('market_hwn', '')}\",",
             "  -- m: wartosc rynkowa, lo: najnizsza cena, med: mediana z 7 dni, u: sztuk na aukcji,",
             "  -- ml: typowa najnizsza cena (mediana najnizszych cen z 7 dni), podstawa wyceny odsprzedazy,",
             "  -- lr: typowa najnizsza cena z ostatniej doby (mediana najnizszych cen z 24 h),",
             "  -- s: szacowana sprzedaz na dzien (bez przestawionych ofert, gdy jest sx),",
             "  -- sx: to samo razem z ofertami wycofanymi i wystawionymi ponownie (gorna granica),",
             "  -- t: czas migawki, n: liczba pomiarow,",
             "  -- pl: nowych aukcji na godzine, p: nowych sztuk na godzine (jak czesto towar jest wystawiany),",
             "  -- sh/bh: godzina UTC najwyzszej/najnizszej ceny, hi/lw: ile razy srednia (1.05 = +5%)",
             "  items = {"]
    for iid in sorted(items):
        d = items[iid]
        body = ",".join(f"{k}={d[k]}" for k in ("m", "lo", "med", "ml", "lr", "u", "s", "sx", "p", "pl", "t", "n", "sh", "bh", "hi", "lw", "hw") if k in d)
        lines.append(f"    [{iid}]={{{body}}},")
    lines.append("  },")
    if hotfix:
        lines += ["  -- hotfix: hotfixy Blizzarda dotyczace towaru (d: data, t: tresc po angielsku,",
                  "  -- k: 1 = nazwa towaru padla w tekscie, 0 = wpis o calej grupie, np. ziolach;",
                  "  -- b/a: typowa najnizsza cena przed hotfixem i po nim, gdy sa pomiary)",
                  "  hotfix = {"]
        for iid in sorted(hotfix):
            parts = []
            for h in hotfix[iid]:
                body = f'd={lua_str(h["d"])},t={lua_str(h["t"])},k={h["k"]}'
                if "b" in h:
                    body += f',b={h["b"]}'
                if "a" in h:
                    body += f',a={h["a"]}'
                parts.append("{" + body + "}")
            lines.append(f"    [{iid}]={{{','.join(parts)}}},")
        lines.append("  },")
    lines += ["}", ""]
    return "\n".join(lines)


def build(data_dir="data", days=30, house=113, now=None):
    rows, nfiles = load(data_dir, days)
    now = now or (max(s[0] for v in rows.values() for s in v) if rows else int(time.time()))
    items = {iid: analyse(samples, now) for iid, samples in rows.items()}
    # tylko towary widziane w ostatniej dobie
    items = {iid: d for iid, d in items.items() if d["t"] >= now - 86400}
    snapshots = len({s[0] for v in rows.values() for s in v})
    # mapa calego rynku: srednia z map towarow o duzej podazy (kazdy towar wazy tyle samo)
    sums, counts = [0.0] * 168, [0] * 168
    for d in items.values():
        rel = d.get("_rel")
        if rel and d["u"] >= HW_MARKET_MIN_UNITS:
            for k, v in enumerate(rel):
                if v is not None:
                    sums[k] += v
                    counts[k] += 1
    market = [sums[k] / counts[k] if counts[k] else None for k in range(168)]
    meta = {"generated": now, "house": house, "days": nfiles, "snapshots": snapshots,
            "market_hw": encode_hw(market) if any(counts) else "",
            "market_hwn": "".join(str(min(9, c)) for c in counts) if any(counts) else ""}
    return to_lua(items, meta, hotfix_table(rows, items)), len(items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--house", type=int, default=113)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    text, count = build(a.data, a.days, a.house)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"Zapisano {count} towarow do {a.out}")


if __name__ == "__main__":
    main()
