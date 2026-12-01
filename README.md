# Wydarzenia we Wrocławiu (według dzielnic)

Prosta strona z nadchodzącymi wydarzeniami we Wrocławiu, podzielonymi na pięć dawnych dzielnic (Stare Miasto, Śródmieście, Krzyki, Fabryczna, Psie Pole): koncerty, teatr, wystawy, festiwale, targi, sport i imprezy plenerowe, spotkania i warsztaty, a także pokazy specjalne i festiwale filmowe. Przy wydarzeniu ukazujemy też osiedle, jeśli da się je ustalić.

**Strona:** https://woland-it.github.io/wydarzenia-wroclaw/

## Jak to działa

- `index.html` – jednostronicowa strona (zakładki dzielnic albo lista na telefonie, filtr rodzaju, opcje „Bezpłatne” i „Dla dzieci”), czyta dane z `data/events.json`.
- `data/events.json` i `data/events.csv` – lista wydarzeń (data, godzina, tytuł, kategoria, miejsce, adres, dzielnica, osiedle, link, źródło).
- `data/venues.json` – słownik miejsc, adresów i kodów pocztowych z przypisaną dzielnicą (i osiedlem, gdy jest znane).
- `data/geocode.json` – pamięć podręczna zapytań do Nominatim (używana tylko gdy dzielnicy nie da się ustalić inaczej, najwyżej 1 zapytanie na sekundę).
- `scripts/update.py` – pobiera dane (tylko biblioteka standardowa Pythona), obejmuje około 8 tygodni, usuwa minione wydarzenia. Gdy któreś źródło nie odpowie, zostają jego poprzednie dane.
- `.github/workflows/update.yml` – GitHub Actions uruchamia skrypt co 3 dni (06:00 UTC, czyli 07:00 czasu polskiego) i zapisuje zmiany, jeśli dane się zmieniły. Można też uruchomić ręcznie: zakładka **Actions → Aktualizacja wydarzeń → Run workflow**.

## Źródła

- [PIK Wrocław](https://pik.wroclaw.pl/kalendarz-wydarzen/) – kalendarz kulturalny miasta (API kalendarza oraz adresy z JSON-LD na stronach wydarzeń),
- [Songkick](https://www.songkick.com/metro-areas/53772-poland-wroclaw) – koncerty w aglomeracji wrocławskiej (JSON-LD),
- [KupBilecik](https://www.kupbilecik.pl/pl/concerts?qc=78) – koncerty we Wrocławiu (JSON-LD),
- [e-teatr.pl](https://e-teatr.pl/) – repertuar teatrów w województwie dolnośląskim, ograniczony do Wrocławia,
- [Narodowe Forum Muzyki](https://www.nfm.wroclaw.pl/repertuar) – repertuar NFM,
- [Opera Wrocławska](https://www.opera.wroclaw.pl/pl/repertuar) – spektakle opery (uzupełnienie e-teatr.pl o dalsze terminy).

Zwykłe seanse kinowe są pomijane, żeby lista nie rozrosła się o repertuar kin. Zostają pokazy specjalne i festiwale filmowe. Wydarzenia wielodniowe (wystawy stałe, lodowiska, jarmarki) zapisujemy jako zakres dat, a nie osobny wiersz na każdy dzień. Dzielnica pochodzi ze źródła, z adresu albo ze słownika miejsc; jeśli się nie da jej ustalić, wydarzenie trafia do zakładki „Nieustalona”. e-teatr.pl zwykle ma tylko bieżący miesiąc.

## Lokalnie

```
python3 scripts/update.py
python3 -m http.server   # i otwórz http://localhost:8000
```
