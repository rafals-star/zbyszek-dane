# Test czytania hotfixow i dopasowania towarow: py test_hotfixes.py
import sys, os, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); os.chdir(HERE)
import hotfixes as h
cooked = """<h2><a name="hotfixes-1" class="anchor" href="#hotfixes-1"></a>Hotfixes</h2>
<hr>
<p><strong>December 18, 2026</strong></p>
<p><strong>Camping</strong></p>
<ul><li>Fixed an issue where the Campfire did not grant Rested.</li></ul>
<p><strong>December 17, 2026</strong></p>
<h3>Professions</h3>
<ul>
<li>Herbalism
<ul><li>Herb nodes now yield twice as many herbs.</li>
<li>Black Lotus can now appear as a bonus herb.</li></ul></li>
<li>Mana Potions and Greater Mana Potions now drop twice as often.</li>
</ul>
<p><strong>December 11, 2026</strong></p>
<h3>Items</h3>
<ul><li>Alchemy<ul>
<li>Elixir of the Whale now requires 2 Dreamfoil (was 3).</li>
<li>Major Frenzy Potion now requires 2 Plaguebloom (was 3) and a Crystal Vial (was Imbued Vial).</li>
<li>Superior Mana Potion now requires 1 Sungrass, 1 Blindweed.</li>
</ul></li>
<li>Fixed &quot;Silk Cloth&quot; tooltip.<br>Second line.</li></ul>
<p>Some longer paragraph text that explains that hotfixes may require realm restarts to take effect and so on.</p>
"""
es = h.split_entries(cooked)
assert len(es) == 8, len(es)
assert es[2]["text"] == "Herbalism: Black Lotus can now appear as a bonus herb." and es[3]["date"] == "2026-12-17" and es[3]["section"] == "Professions"
names = h.load_names()
ids = {13468, 13466, 8925, 8838, 8839, 3827, 6149, 13443, 4306, 13463, 13465, 2589}
hits = h.match(es, names, ids)
assert {x["kind"] for x in hits[13468]} >= {"name"}          # Black Lotus po nazwie
assert any(x["kind"] == "category" for x in hits[13463])       # Dreamfoil jako ziolo (17.12) i po nazwie (11.12)
assert any(x["kind"] == "name" for x in hits[13463])
assert 3827 in hits and 6149 in hits                           # Mana Potion i Greater Mana Potion (liczba mnoga)
assert not any(x["date"] == "2026-12-17" and x["kind"] == "name" for x in hits[13443])
assert 2589 not in hits                                        # "Silk Cloth" nie robi wpisu o wszystkich tkaninach
assert any(x["date"] == "2026-12-11" for x in hits[13443])     # ale jest 11.12 po nazwie
assert [x["date"] for x in hits[3827]] == ["2026-12-17"], hits[3827]
print("OK")
