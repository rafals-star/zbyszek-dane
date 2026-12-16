#!/usr/bin/env python3
"""Zbyszek: z plikow data/*.csv buduje plik Dane.lua dla addonu.

    py build_addon.py --out "C:\\...\\Interface\\AddOns\\Zbyszek\\Dane.lua"

Dla kazdego towaru liczy: aktualna cene, mediane z 7 dni, szacowana sprzedaz na dzien
oraz profil godzinowy (o ktorej godzinie UTC cena jest zwykle najnizsza i najwyzsza).
Godziny sa w UTC; addon sam przelicza je na czas Twojego komputera.
"""
import argparse
import csv
import glob
import os
import statistics
import time

MIN_DAYS_PER_HOUR = 3      # ile roznych dni musi miec godzina, zeby trafic do profilu
MIN_HOURS_IN_PROFILE = 12  # ile godzin doby musi byc pokrytych, zeby podac pory dnia


def load(data_dir, days):
    """Wiersze: ts, item, min, market, units, listings, sold[, posted, newl].
    Czytane po pozycji, bo starsze pliki nie maja dwoch ostatnich kolumn."""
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
                    rows.setdefault(int(r[1]), []).append(
                        (int(r[0]), int(r[2]), int(r[3]), int(r[4]), int(r[6] or 0), posted, newl))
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
    span = (week[-1][0] - week[0][0]) / 86400 if len(week) > 1 else 0
    if span >= 0.5:
        out["s"] = round(sum(s[4] for s in week) / span, 1)   # sprzedaz na dzien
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
    return out


def to_lua(items, meta):
    lines = ["-- Plik wygenerowany przez build_addon.py. Nie edytuj recznie.",
             "ZbyszekData = {",
             f"  generated = {meta['generated']}, house = {meta['house']}, days = {meta['days']}, "
             f"snapshots = {meta['snapshots']},",
             "  -- m: wartosc rynkowa, lo: najnizsza cena, med: mediana z 7 dni, u: sztuk na aukcji,",
             "  -- ml: typowa najnizsza cena (mediana najnizszych cen z 7 dni), podstawa wyceny odsprzedazy,",
             "  -- s: szacowana sprzedaz na dzien, t: czas migawki, n: liczba pomiarow,",
             "  -- pl: nowych aukcji na godzine, p: nowych sztuk na godzine (jak czesto towar jest wystawiany),",
             "  -- sh/bh: godzina UTC najwyzszej/najnizszej ceny, hi/lw: ile razy srednia (1.05 = +5%)",
             "  items = {"]
    for iid in sorted(items):
        d = items[iid]
        body = ",".join(f"{k}={d[k]}" for k in ("m", "lo", "med", "ml", "u", "s", "p", "pl", "t", "n", "sh", "bh", "hi", "lw") if k in d)
        lines.append(f"    [{iid}]={{{body}}},")
    lines += ["  },", "}", ""]
    return "\n".join(lines)


def build(data_dir="data", days=30, house=113, now=None):
    rows, nfiles = load(data_dir, days)
    now = now or (max(s[0] for v in rows.values() for s in v) if rows else int(time.time()))
    items = {iid: analyse(samples, now) for iid, samples in rows.items()}
    # tylko towary widziane w ostatniej dobie
    items = {iid: d for iid, d in items.items() if d["t"] >= now - 86400}
    snapshots = len({s[0] for v in rows.values() for s in v})
    return to_lua(items, {"generated": now, "house": house, "days": nfiles, "snapshots": snapshots}), len(items)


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
