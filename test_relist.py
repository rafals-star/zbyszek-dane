# Test wykrywania przestawionych ofert: py test_relist.py
import sys, os, tempfile, csv
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect as c
A = lambda id_, item, qty, price, tl="LONG": {"id": id_, "item": {"id": item}, "quantity": qty, "unit_price": price, "time_left": tl}
prev = c.snapshot_state([
    A(1, 100, 150, 2797),   # moja: wycofana i wystawiona taniej -> przestawienie
    A(2, 100, 20, 2600),    # kupiona w calosci, brak nowej oferty z qty 20 -> sprzedaz
    A(3, 100, 50, 2598),    # czesciowo kupiona: 50 -> 30
    A(4, 100, 5, 2590, "SHORT"),  # wygasla -> ani sprzedaz, ani przestawienie
    A(5, 200, 10, 500),     # zniknela, nowa 10 szt. DROZSZA -> liczy sie jako sprzedaz
    A(6, 300, 1, 100), A(7, 300, 1, 100),  # dwie znikaja, jedna nowa po 99 -> 1 przestawienie
])
cur = c.snapshot_state([
    A(3, 100, 30, 2598),
    A(10, 100, 150, 2591),
    A(11, 200, 10, 600),
    A(12, 300, 1, 99),
])
sold = c.estimate_sold(prev, cur)
rel = c.estimate_relist(prev, cur)
pos = c.estimate_posted(prev, cur)
assert pos == {100: [150, 1], 200: [10, 1], 300: [1, 1]}, pos
# stan w starym formacie (3 pola) tez musi przejsc przez wszystkie funkcje
old3 = {k: v[:3] for k, v in prev.items()}
c.estimate_sold(old3, cur); c.estimate_posted(old3, cur)
print("sold", sold, "relist", rel)
assert sold == {100: 150 + 20 + 20, 200: 10, 300: 2}, sold
assert rel == {100: 150, 300: 1}, rel
# stary format stanu (bez ceny) -> None
old = {k: v[:3] for k, v in prev.items()}
assert c.estimate_relist(old, cur) is None
# zapis CSV: nowa kolumna, a przy braku oceny pusta
d = tempfile.mkdtemp()
summary = c.summarize([A(10, 100, 150, 2591)])
p = c.append_rows(1797760000, summary, sold, d, {100: (150, 1)}, rel)
p = c.append_rows(1797763600, summary, sold, d, {100: (150, 1)}, None)
rows = list(csv.reader(open(p)))
print(rows)
assert rows[0][-1] == "relist" and rows[1][9] == "150" and rows[2][9] == ""
# build_addon: s bez przestawien, sx surowe
import build_addon as b
d2 = tempfile.mkdtemp()
with open(os.path.join(d2, "2026-12-20.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(c.FIELDS)
    for h in range(25):
        w.writerow([1797700000 + h * 3600, 100, 2590, 2600, 500, 10, 100, 120, 3, 80 if h > 0 else ""])
text, n = b.build(d2)
line = [l for l in text.splitlines() if l.strip().startswith("[100]")][0]
print(line)
assert "s=500.9" in line and "sx=2504.3" in line and "lr=2590" in line, line  # 20 vs 100 na godzine, 23 h
print("OK")
