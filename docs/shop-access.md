# Sklepy, do których bot nie ma dostępu: stan i legalne drogi

Stan na 2026-12-01. Zasada projektu: uczciwy User-Agent, robots.txt, bez omijania blokad (bez udawania przeglądarki, proxy, CAPTCHA).
Poniżej tylko to, co faktycznie sprawdziłem; czego nie dało się zweryfikować, jest tak oznaczone.

| Sklep | Co ustaliłem | Legalna droga |
|---|---|---|
| **Media Expert** | robots.txt czytelny; listing, produkt, sitemap i regulamin: **403** przy uczciwym UA. Regulaminu nie mogłem przeczytać (blokada botów; otwarcie strony w Twojej przeglądarce przez agenta zostało zablokowane przez zabezpieczenia sesji, więc nie ponawiałem). Publiczne wyniki wyszukiwania nie wskazały jawnego zakazu scrapingu, ale to nie jest dowód. | Program partnerski przez sieć Performers (kontakt na stronie programu: program.partnerski@me.pl); publicznej specyfikacji feedu nie znalazłem. **Ręczne oferty** (`manual_offers.yml`). Informacyjnie: ceny z **Skąpca**. |
| **RTV Euro AGD** (Euro-net) | robots.txt i sitemapy czytelne (boty AI są jawnie dozwolone w robots.txt), ale listing i produkt: **403** przy uczciwym UA. Regulaminu nie znalazłem w wynikach wyszukiwania. | Program partnerski (TradeDoubler/Admitad; sieci oferują feedy w formacie Google Merchant/CSV): po zdobyciu feedu wpisz adres do `EURO_FEED_URL` i włącz wpis w `shops.yml` (`feeds:`). **Ręczne oferty.** |
| **OleOle!** (ta sama grupa) | strona główna 200, **listingi 403** (ta sama platforma co Euro). | jak wyżej |
| Avans, Electro | strona główna **403**. | feed partnerski albo ręczne oferty |
| ovolt.eu, Kaufland.pl | robots.txt i strona główna **403**. | ręczne oferty |
| erli.pl | robots.txt: `Disallow: /` dla wszystkich botów, więc **nie wolno**. | brak |
| Empik | strona główna 200, robots.txt dopuszcza kategorie, ale w jego mapie kategorii nie ma kart graficznych, procesorów, RAM ani płyt (tylko pojedyncze obudowy i dyski innych marek). | nie nadaje się jako źródło |
| Ultimo, PCSpot, DigitalBox | strona główna 200, robots.txt dopuszcza; nie znalazłem w nich linków do kategorii podzespołów (nie badałem dalej). | niszowe; ewentualni kandydaci na później |
| Kakto | robots.txt: `Disallow: /` dla wszystkich botów. | brak |
| Optimus, Vobis | Optimus: błąd SSL przy połączeniu; Vobis: odpowiedź 202 (strona z wyzwaniem). | brak (nie obchodzimy) |
| **Amazon.pl** | Warunki korzystania (wg źródeł wtórnych, oryginału nie czytałem) zabraniają automatycznego pobierania danych bez zgody. Oficjalne API produktowe (PA-API 5.0) jest dla zaakceptowanych uczestników programu Associates (wymóg: min. 3 kwalifikowane sprzedaże w 180 dni) i ma być zastąpione przez Creators API; zasad dla Amazon.pl dokładnie nie sprawdziłem. | **Nie scrapujemy.** Opcje: ręczne oferty albo oficjalne API po dołączeniu do programu Associates (wymaga Twojego konta). |
| Ceneo | strona główna przekierowuje boty na CAPTCHA; robots.txt zabrania kategorii i produktów. | brak (nie obchodzimy CAPTCHA) |
| Skąpiec | kategorie (także z filtrami w ścieżce) i karty produktów dostępne (200) również z GitHuba, robots.txt dopuszcza; regulaminu pod kątem automatycznego pobierania jednoznacznie nie ustaliłem. | **Źródło cen w każdym przebiegu** dla dużych sklepów bez dostępu (do 60 kart produktów, odstęp 5 s) |
| x-kom, Komputronik, Proshop (z GitHuba) | wyzwanie Cloudflare dla adresów centrów danych (`Cf-Mitigated: challenge`); z adresu domowego działają. | ceny przez Skąpiec; ewentualnie program Cloudflare Verified Bots (niepewne) |

## Co jest gotowe w bocie
1. **Ręczne oferty** (`manual_offers.yml`): wpisujesz cenę ze strony sklepu i datę; bot ocenia ją matcherem, ale nie odwiedza sklepu. Ważne 7 dni.
2. **Importer feedów afiliacyjnych** (`gpubot/feeds.py`, `feeds:` w `shops.yml`): Google Merchant i Ceneo XML. Adres feedu zawiera token, więc trzymasz go w zmiennej środowiskowej / sekrecie GitHuba, a nie w pliku. Domyślnie wyłączone, bo nie mam żadnego feedu.
3. **Skąpiec** jako ręczne narzędzie do podglądu cen w sklepach spoza listy.

## Co musisz zrobić Ty, jeśli chcesz tych sklepów
- Zgłosić się do programu partnerskiego wybranego sklepu (RTV Euro AGD, Media Expert) i poprosić o feed produktowy. To wymaga Twojego konta w sieci afiliacyjnej, więc nie robię tego za Ciebie.
- Albo regularnie wpisywać dobre oferty do `manual_offers.yml`.
