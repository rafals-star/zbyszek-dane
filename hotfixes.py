#!/usr/bin/env python3
"""Zbyszek: hotfixy WoW Forever przypisane do towarow z aukcji.

Pobiera oficjalny watek z hotfixami na forum Blizzarda (Discourse, format JSON), dzieli go
na wpisy (data, sekcja, tekst) i szuka w kazdym wpisie nazw towarow, ktore zbiera kolektor.
Wynik: data/meta/hotfixes.json, z ktorego build_addon.py robi linie w tooltipie addonu
(tresc zmiany oraz cena przed i po hotfixie, liczone z naszych danych).

Nazwy towarow (po angielsku, bo tak pisze Blizzard) sa w data/meta/names.json. Brakujace nazwy
(nowe przedmioty z Forever) skrypt dociaga z API przedmiotow Blizzarda, jesli dziala.

Ten skrypt nigdy nie przerywa zbierania cen: przy kazdym bledzie konczy sie kodem 0
i zostawia poprzedni data/meta/hotfixes.json.
"""
import csv
import glob
import html
import html.parser
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

THREAD_URL = os.environ.get("ZB_HOTFIX_URL", "https://us.forums.blizzard.com/en/wow/t/2403040.json")
META_DIR = os.path.join("data", "meta")
NAMES_PATH = os.path.join(META_DIR, "names.json")
OUT_PATH = os.path.join(META_DIR, "hotfixes.json")
DATA_DIR = "data"
REFRESH_SECONDS = 3 * 3600      # watek pobieramy najwyzej co 3 godziny
MATCH_VERSION = 2               # zmiana zasad dopasowania wymusza ponowne przeliczenie
KEEP_DAYS = 45                  # starsze wpisy nie trafiaja do pliku
MAX_NEW_NAMES = 60              # ile brakujacych nazw najwyzej dociagac z API w jednym przebiegu
RETRY_DAYS = 7                  # po ilu dniach ponowic nieudane pytanie o nazwe
ITEM_NAMESPACES = ["static-forever-eu", "static-forever-us"]
USER_AGENT = "zbyszek-kolektor/1.0 (github.com/rafals-star/zbyszek-dane)"

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
DATE_RE = re.compile(r"^\s*([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})\s*$")
# Wpis dotyczy calej grupy towarow (podklasa z names.json), gdy mowi o grupie (np. "herbs")
# i o ilosci (zbiory, dropy, dostepnosc). Tylko ziola: "cloth" i "leather" w hotfixach to
# najczesciej rodzaj zbroi, a nie tkanina czy skora do craftu.
CATEGORY_WORDS = [
    (re.compile(r"\bherbs\b", re.I),
     re.compile(r"harvest|yield|per node|drop|availab|increas|decreas|reduc|doubl", re.I), "Herb"),
]


def parse_date(text):
    m = DATE_RE.match(text)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return "%04d-%02d-%02d" % (int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))


class HotfixParser(html.parser.HTMLParser):
    """Dzieli HTML pierwszego posta na wpisy: {date, section, text}.

    Data: akapit z samym pogrubionym tekstem w stylu "December 17, 2026".
    Sekcja: naglowek h1-h6 albo pogrubiony akapit, ktory nie jest data.
    Wpis: kazdy punkt listy; tekst = punkty nadrzedne + wlasny tekst ("Alchemy: Elixir ...").
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries = []
        self.date = None
        self.section = ""
        self.stack = []         # wlasne teksty otwartych punktow listy
        self.block = None       # zbierany tekst naglowka albo akapitu
        self.block_tag = None

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self._flush_li()
            self.stack.append({"parts": [], "own": None})
        elif tag in ("ul", "ol"):
            self._flush_li(has_children=True)
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p") and not self.stack:
            self.block, self.block_tag = [], tag
        elif tag == "br" and self.stack:
            self.stack[-1]["parts"].append(" ")

    def handle_endtag(self, tag):
        if tag == "li" and self.stack:
            self._flush_li()
            self.stack.pop()
        elif tag == self.block_tag and self.block is not None:
            text = " ".join("".join(self.block).split())
            self.block, self.block_tag = None, None
            if not text:
                return
            d = parse_date(text)
            if d:
                self.date, self.section = d, ""
            elif tag != "p" or len(text) <= 40:
                self.section = text

    def handle_data(self, data):
        if self.stack:
            if self.stack[-1]["own"] is None:
                self.stack[-1]["parts"].append(data)
        elif self.block is not None:
            self.block.append(data)

    def _flush_li(self, has_children=False):
        """Zapisuje wlasny tekst biezacego punktu (przed listami podrzednymi) jako wpis.
        Kazdy punkt zapisuje sie raz; jego tekst zostaje jako rodzic punktow podrzednych."""
        if not self.stack or self.stack[-1]["own"] is not None:
            return
        own = " ".join("".join(self.stack[-1]["parts"]).split())
        self.stack[-1]["own"] = own
        # punkt z podpunktami i krotkim tekstem ("Alchemy", "Druid") to tylko naglowek
        if has_children and len(own.split()) < 5:
            return
        if own and self.date is not None:
            parents = [p["own"] for p in self.stack[:-1] if p["own"]]
            self.entries.append({"date": self.date, "section": self.section,
                                 "text": ": ".join(parents + [own])})

    def close(self):
        super().close()
        self._flush_li()


def split_entries(cooked):
    p = HotfixParser()
    p.feed(cooked)
    p.close()
    return [e for e in p.entries if e["text"].strip()]


def fetch_json(url, headers=None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                               **(headers or {})})
    with opener(req, timeout=60) as resp:
        return json.loads(resp.read())


def thread_entries(opener=urllib.request.urlopen):
    """Wpisy z postow Blizzarda w watku (pierwszy post to zbiorcza lista hotfixow)."""
    topic = fetch_json(THREAD_URL, opener=opener)
    posts = (topic.get("post_stream") or {}).get("posts") or []
    entries = []
    for post in posts:
        if post.get("post_number") not in (None, 1) and not post.get("staff"):
            continue
        entries += split_entries(post.get("cooked") or "")
    # ten sam wpis moze byc w kilku postach
    seen, uniq = set(), []
    for e in entries:
        key = (e["date"], e["text"])
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    return uniq


def load_names(path=NAMES_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def collected_ids(data_dir=DATA_DIR):
    files = sorted(glob.glob(os.path.join(data_dir, "*.csv")))[-2:]
    ids = set()
    for path in files:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.reader(f):
                if len(r) > 1 and r[0] != "ts":
                    try:
                        ids.add(int(r[1]))
                    except ValueError:
                        pass
    return ids


def fill_names(names, ids, token, opener=urllib.request.urlopen, region="eu"):
    """Dociaga z API nazwy towarow, ktorych nie ma w names.json. Nieznalezione zapisuje jako
    pusta nazwe z data proby, zeby nie pytac o nie co godzine; ponawia po RETRY_DAYS dniach."""
    now = int(time.time())

    def wanted(i):
        v = names.get(str(i))
        return v is None or (not v[0] and len(v) > 2 and now - v[2] > RETRY_DAYS * 86400)
    missing = [i for i in sorted(ids) if wanted(i)][:MAX_NEW_NAMES]
    added = 0
    for iid in missing:
        name, sub = "", ""
        for ns in ITEM_NAMESPACES:
            q = urllib.parse.urlencode({"namespace": ns, "locale": "en_GB"})
            try:
                d = fetch_json(f"https://{region}.api.blizzard.com/data/wow/item/{iid}?{q}",
                               {"Authorization": "Bearer " + token}, opener)
            except Exception:
                continue
            name = d.get("name") or ""
            if isinstance(name, dict):
                name = name.get("en_GB") or name.get("en_US") or ""
            sub = ((d.get("item_subclass") or {}).get("name")) or ""
            if isinstance(sub, dict):
                sub = sub.get("en_GB") or sub.get("en_US") or ""
            break
        names[str(iid)] = [name, sub] if name else ["", "", now]
        added += 1 if name else 0
    return added


def match(entries, names, ids):
    """{item: [wpis, ...]} dla towarow zbieranych przez kolektor. kind: "name" (nazwa padla
    w tekscie) albo "category" (np. wpis o ziolach dla wszystkich ziol)."""
    patterns = []
    for sid, v in names.items():
        iid, name, sub = int(sid), v[0], (v[1] if len(v) > 1 else "")
        if iid not in ids or not name or len(name) < 4:
            continue
        patterns.append((len(name), iid, re.compile(r"(?<![\w'])" + re.escape(name) + r"(?:s|es)?(?![\w'])"), sub))
    # najpierw dluzsze nazwy, a dopasowany fragment wycinamy: "Superior Mana Potion" nie liczy sie
    # jako "Mana Potion"
    patterns = [p[1:] for p in sorted(patterns, key=lambda p: -p[0])]
    out = {}
    for e in entries:
        hit = set()
        rest = e["text"]
        for iid, pat, _ in patterns:
            if pat.search(rest):
                hit.add(iid)
                out.setdefault(iid, []).append({**e, "kind": "name"})
                rest = pat.sub(" ", rest)
        # slowo kategorii liczy sie tylko poza nazwami towarow ("Silk Cloth" to nie wpis o tkaninach)
        for word, amount, subclass in CATEGORY_WORDS:
            if word.search(rest) and amount.search(rest):
                for iid, _, sub in patterns:
                    if sub == subclass and iid not in hit:
                        hit.add(iid)
                        out.setdefault(iid, []).append({**e, "kind": "category"})
    return out


def main():
    os.makedirs(META_DIR, exist_ok=True)
    prev = {}
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    now = int(time.time())
    if (prev.get("fetched") and now - prev["fetched"] < REFRESH_SECONDS and prev.get("v") == MATCH_VERSION
            and "--force" not in sys.argv):
        print("Hotfixy: swieze, pomijam pobieranie.")
        return
    try:
        entries = thread_entries()
    except Exception as e:  # noqa: BLE001 - nic nie moze zatrzymac zbierania cen
        print(f"Hotfixy: nie udalo sie pobrac watku ({e}); zostaje poprzedni plik.")
        return
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - KEEP_DAYS * 86400))
    entries = [e for e in entries if e["date"] >= cutoff]
    names = load_names()
    ids = collected_ids()
    cid, secret = os.environ.get("BLIZZ_CLIENT_ID"), os.environ.get("BLIZZ_CLIENT_SECRET")
    if cid and secret:
        try:
            import collect
            token = collect.get_token(cid, secret)
            added = fill_names(names, ids, token)
            with open(NAMES_PATH, "w", encoding="utf-8") as f:
                json.dump(names, f, separators=(",", ":"), sort_keys=True)
            print(f"Hotfixy: dociagnieto {added} nazw towarow.")
        except Exception as e:  # noqa: BLE001
            print(f"Hotfixy: API nazw niedostepne ({e}).")
    hits = match(entries, names, ids)
    out = {"fetched": now, "v": MATCH_VERSION, "source": THREAD_URL, "entries": len(entries),
           "items": {str(k): v for k, v in sorted(hits.items())}}
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f"Hotfixy: {len(entries)} wpisow z {KEEP_DAYS} dni, dopasowane towary: {len(hits)}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"Hotfixy: blad ({e}); zbieranie cen dziala dalej.")
