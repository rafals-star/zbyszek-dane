# zbyszek-dane

Kolektor cen z aukcji WoW Forever dla addonu Zbyszek. Zrodlo: oficjalne API Blizzarda
(`dynamic-forever-eu`, ruleset 1 = PvP, dom 113 = Horda PvP; potwierdzone porownaniem z gra 16.12.2026).

- `collect.py`: co godzine dopisuje do `data/RRRR-MM-DD.csv` jeden wiersz na towar
  (ts, item, min, market, units, listings, sold). Ceny w miedziakach za sztuke.
- `.github/workflows/collect.yml`: uruchamia kolektor co godzine na GitHub Actions.
- `build_addon.py`: z plikow `data/` buduje `Dane.lua` dla addonu.
- `probe.py`, `probe2.py`: testy polaczenia.

Sekrety repozytorium (Settings > Secrets and variables > Actions): `BLIZZ_CLIENT_ID`, `BLIZZ_CLIENT_SECRET`.

Uwagi: `sold` to przyblizenie (anulowana aukcja wyglada jak sprzedana). Od 20.12.2026 kolumna
`relist` liczy sztuki, ktore zniknely i wrocily jako nowa oferta tej samej wielkosci za cene nie wyzsza
(wycofanie i podciecie); `build_addon.py` odejmuje je od sprzedazy (`s`), a surowa liczba idzie jako `sx`. Zbierane sa tylko
towary w stackach (commodities). Blizzard nie dokumentuje tych adresow, moga sie zmienic.

Hotfixy: `hotfixes.py` (wolany na koncu `collect.py`, najwyzej co 3 godziny) czyta oficjalny watek
z hotfixami na forum Blizzarda i przypisuje wpisy do towarow po angielskich nazwach z
`data/meta/names.json` (brakujace nazwy dociaga z API przedmiotow). Wynik: `data/meta/hotfixes.json`;
`build_addon.py` dopisuje do `Dane.lua` tabele `hotfix` z cena przed i po. Blad tutaj nie zatrzymuje
zbierania cen. Testy: `test_relist.py`, `test_hotfixes.py`.
