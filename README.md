# gpu-price-bot

Darmowy bot, który pilnuje cen **całego zestawu do komputera gamingowego 1440p** (AM5, DDR5, cel 8000 zł, limit 8500 zł) w polskich sklepach.
Zapisuje historię cen w SQLite, wysyła alerty na Discorda, liczy koszt gotowych wariantów zestawu i publikuje dashboard na GitHub Pages.
Wszystko działa za darmo: Python, GitHub Actions i GitHub Pages w publicznym repo.

## Zasada zestawu

Najpierw **mocne GPU**, potem **procesor, który go nie ogranicza**, a pozostałe części mają je dopełniać. Kolejność modeli od najlepszego jest w `watchlist.yml` (`priorities`, do Twojej edycji).
Bot proponuje „rekomendowany” wariant: najmocniejsze GPU (potem CPU) mieszczące się w **celu 8000 zł**; gdy nic się w nim nie mieści, wybiera najmocniejsze w **limicie 8500 zł**; gdy nie mieści się nic, pokazuje najbliższy i ile brakuje.
RAM to zawsze **32 GB DDR5 (2×16 GB)**; realnie będzie CL36, ale jeśli jest niższe CL w cenie do +15% (`ram_cl_prefer_pct`), bot wybiera niższe CL.

## Co śledzi

| Slot | Tryb | Wymagania (domyślnie, do zmiany w `watchlist.yml`) |
|---|---|---|
| GPU | model | RTX 5070 Ti, RX 9070 XT, RX 9070, RTX 5070, RTX 4070 Super, RX 7800 XT, RTX 5060 Ti 16GB, RX 9060 XT 16GB, RTX 5060 Ti 8GB (od najmocniejszej; tańsze karty, żeby zestaw mieścił się w budżecie) |
| CPU | model | Ryzen 5 7500F (BOX), 5 9600X, 7 7800X3D, 7 9800X3D |
| Płyta | spec | AM5, B650/B650E/B850/X870, DDR5, ATX lub mATX, limit ceny 900 zł |
| RAM | spec | 32 GB jako 2×16 GB DDR5, 6000 MT/s, CL30–CL36; EXPO mile widziane (brak etykiety w tytule nie blokuje); niższe CL wygrywa do +15% ceny |
| SSD | spec | 1 TB, M.2 NVMe PCIe Gen4, odczyt ≥ 5000 MB/s, bez QLC bez cache |
| Zasilacz | spec | ATX 3.1, 80 PLUS Gold+, modularny, moc dobrana do GPU, zaufane marki; jeśli 750 W kosztuje do 10% więcej, wybieramy 750 W |
| Chłodzenie | spec | wieżowe powietrzne 120/140 mm, AM5, tylko znane marki (Thermalright, Endorfy, be quiet!, Noctua, DeepCool, Arctic...); TDP ≥ 150 W i ≥ 1,3× TDP procesora z wariantu (np. 156 W dla X3D) |
| Obudowa | spec | standard ATX (mid tower), tylko znane marki (Endorfy, be quiet!, Krux, Lian Li, Cougar, Fractal Design...); karta ≥ 340 mm, mesh i min. 2 wentylatory (brak danych = ostrzeżenie, sprzeczne dane = odrzucenie) |

Tryb **model** = dokładna nazwa (RX 9070 ≠ RX 9070 XT, RTX 5060 Ti 16GB ≠ 8GB). Tryb **spec** = bot wybiera najtańszą ofertę spełniającą wymagania.
Oferty, którym brakuje danych (np. brak CL w tytule), trafiają do zakładki **Do weryfikacji** zamiast do rankingu.

**Sklepy:** x-kom, al.to, Morele, Komputronik, Proshop, Sferis, Media Markt, Neonet.
**Pominięte:** Media Expert i RTV Euro AGD (zwracają 403 także przy uczciwym User-Agencie; nie obchodzimy blokad), Optimus (brak adresu kategorii; możesz dodać w `shops.yml` + profil parsera).

## Sklepy blokujące boty: legalne drogi

Szczegóły i wyniki sprawdzania polityk (Media Expert, RTV Euro AGD, OleOle!, Amazon i inne) są w [docs/shop-access.md](docs/shop-access.md).
**Skąpiec (działa w każdym przebiegu):** ceny dużych sklepów, do których bot nie ma dostępu (x-kom, Komputronik i Proshop z serwerów GitHuba, Media Expert, RTV Euro AGD, OleOle!, Amazon, Avans, Electro, Empik), bot bierze z kart produktów porównywarki Skąpiec.pl (strony dozwolone w robots.txt). Oferty mają w nazwie sklepu dopisek „(Skąpiec)”, link prowadzi przez Skąpiec do sklepu, a cena może być lekko opóźniona i nie ma kosztu dostawy. Sklepy pobrane w danym przebiegu bezpośrednio są pomijane.

Skrót: nie omijamy blokad. Zostają też **feedy z programów partnerskich** (sekcja `feeds:` w `shops.yml`, adres feedu w zmiennej środowiskowej) oraz **ręczne oferty** poniżej.

## Ręczne oferty (sklepy blokujące boty)

RTV Euro AGD i Media Expert blokują boty, więc bot ich nie pobiera. Jeśli sam znajdziesz tam dobrą cenę, wpisz ją do `manual_offers.yml` (sklep, część, nazwa, link, cena, data sprawdzenia).
Bot oceni ofertę tym samym matcherem i uwzględni ją w rankingu i zestawach (z plakietką „ręcznie”). Oferta starsza niż 7 dni jest pomijana, więc trzeba ją odświeżyć.

## Jak liczone są ceny

- `price_effective` = najlepsza cena (z kodem rabatowym **ze sklepu**, jeśli jest ważny) + najtańsza dostawa; odbiór osobisty za 0 zł się liczy.
- Kody z **Pepper.pl** są „niezweryfikowane”: pokazujemy je obok oferty, ale **nie obniżają** `price_effective`.
- Zapisujemy cenę katalogową, cenę z kodem, kod, warunki, ważność i najniższą cenę z 30 dni (Omnibus).
- Podejrzana promocja: cena „przed” wyższa niż Omnibus o >10% → flaga ⚠ i brak alertu z samej obniżki.
- Bot **nie dodaje niczego do koszyka** i nie składa zamówień.

## Alerty (Discord)

Per model lub slot: nowe historyczne minimum, spadek ≥ 5% względem mediany 7 dni, cena poniżej Twojego progu (`max_price` przy modelu, `alert_below` przy slocie).
Codzienne podsumowanie (pierwszy przebieg po 7:00 czasu polskiego): tabela wariantów A–D (koszt, czy mieści się w budżecie, różnica w zł, koszyk w jednym sklepie), największe zmiany cen, liczba ofert do weryfikacji i problemy ze sklepami.

**Warianty:** A–K (od RTX 5070 Ti + Ryzen 7 9800X3D po RX 9060 XT + Ryzen 5 9600X), na dashboardzie od najmocniejszego GPU.

**Dwa koszty zestawu:** „suma najtańszych części” (dostawa przy każdej części) oraz „koszyk w jednym sklepie” (najtańszy sklep mający wszystkie części, dostawa raz, progi darmowej dostawy z `free_shipping_from` w `shops.yml`).

## Powiadomienia Discord: cicho

Wiadomości bota są wysyłane jako **ciche** (flaga `@silent`): nie wywołują powiadomień push ani desktopowych u nikogo, niezależnie od ustawień serwera, i nigdy nikogo nie wspominają (`@everyone`, `@here`, role).
Wiadomości po prostu pojawiają się w kanale. Jeśli sam chcesz dostawać powiadomienia, ustaw w Discordzie dla tego kanału „Wszystkie wiadomości” tylko u siebie (prawy klik na kanale, Ustawienia powiadomień).
Tryb cichy można wyłączyć zmienną `DISCORD_SILENT=0`.

## Instalacja lokalna (Windows)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m gpubot run --dry-run      # próbny przebieg na żywo, nic nie zapisuje
```

Polecenia:

| Polecenie | Co robi |
|---|---|
| `python -m gpubot run [--dry-run] [--shop X] [--slot Y] [--max-pages N]` | przebieg: listingi → dopasowanie → ceny → baza → alerty → eksport dashboardu |
| `python -m gpubot export` | odświeża `site/data/data.json` z bazy |
| `python -m gpubot summary [--send]` | podsumowanie dzienne na żądanie |
| `python -m gpubot test-alert` | jedna wiadomość testowa na Twój webhook |
| `python -m gpubot probe-slots` | sonda: które sklepy dają dane dla których slotów |
| `python -m gpubot discover-shops` | opcjonalnie: sklepy ze Skąpca poza naszą listą (ręcznie, rzadko) |

Podgląd dashboardu: `python -m http.server 8765 --directory site` i otwórz http://localhost:8765/.

## Krok po kroku: Discord (robisz sam)

1. Na swoim serwerze: **Ustawienia kanału → Integracje → Webhooki → Nowy webhook**, skopiuj adres.
2. Lokalnie: skopiuj `.env.example` do `.env` i wpisz adres po `DISCORD_WEBHOOK_URL=` (plik `.env` jest w `.gitignore`), albo ustaw zmienną: `$env:DISCORD_WEBHOOK_URL = '...'`.
3. Sprawdź: `.venv\Scripts\python.exe -m gpubot test-alert`.

Adres webhooka nigdy nie trafia do repo ani do logów (jest maskowany).

## Krok po kroku: GitHub (robisz sam)

1. Utwórz **puste publiczne** repo `gpu-price-bot` (bez README i licencji).
2. W katalogu projektu:
   ```powershell
   git remote add origin https://github.com/<login>/gpu-price-bot.git
   git push -u origin main
   ```
3. **Settings → Secrets and variables → Actions → New repository secret**: `DISCORD_WEBHOOK_URL`.
4. **Settings → Pages → Source: GitHub Actions**.
5. Zakładka **Actions**: włącz workflowy, uruchom ręcznie „Przebieg bota” (Run workflow). Po zakończeniu dashboard jest pod `https://<login>.github.io/gpu-price-bot/`.
6. W `shops.yml` zmień `user_agent` na wersję z adresem Twojego repo, np. `gpu-price-bot/0.1 (hobby, non-commercial price monitor; +https://github.com/<login>/gpu-price-bot)`.

Harmonogram: `15 */4 * * *` (co 4 godziny). Baza trzymana jest na osobnej gałęzi `data` (jeden nadpisywany commit, repo nie puchnie).
**Uwaga:** GitHub wyłącza zaplanowane workflowy w publicznym repo po 60 dniach bez aktywności. Wystarczy wejść w Actions i kliknąć „Enable workflow”.
Przy opóźnieniach crona (bywa kilkadziesiąt minut) nic się nie psuje, a podsumowanie dzienne i tak idzie raz na dobę.

### Dla kolegi (własna kopia)

1. Kliknij **Fork** na GitHubie.
2. W swoim forku dodaj własny sekret `DISCORD_WEBHOOK_URL` (swój webhook, na swoim serwerze) i włącz Pages (Source: GitHub Actions) oraz Actions.
3. Zmień `watchlist.yml` pod siebie (modele, budżet, limity) i uruchom workflow ręcznie.
Możesz też zaprosić go na swój serwer Discord i przesłać link do dashboardu.

## Tryb lokalny (Harmonogram zadań Windows)

Gdy sklep blokuje serwery GitHuba, a Twój komputer nie:

```powershell
.\scripts\run_local.ps1                 # jeden przebieg
.\scripts\run_local.ps1 -PushData       # + wypchnij bazę na gałąź data (jeden dashboard dla wszystkich)
.\scripts\install_task.ps1              # zadanie co 4 h (uruchom raz)
```

Zadanie usuniesz: `Unregister-ScheduledTask -TaskName gpu-price-bot -Confirm:$false`.

## Konfiguracja

- `watchlist.yml`: sloty, wymagania, wariant zestawu, budżet, tabela `psu_by_gpu`, progi alertów. Walidowany przy starcie (błędy po polsku).
- `shops.yml`: sklepy, adresy kategorii, odstępy (`delay_s` ≥ 3 s), `max_pages`, progi darmowej dostawy.
- Dodanie sklepu = wpis w `shops.yml` + profil parsera w `gpubot/scrapers/profiles.py` (JSON-LD `ItemList` albo karty HTML).

## Zasady pobierania danych

Uczciwy User-Agent (nazwa bota, bez udawania przeglądarki), respektowanie `robots.txt`, odstępy 4–8 s na sklep, 429 → jedno ponowienie po 60 s, a potem koniec dla tego sklepu.
**Nie omijamy zabezpieczeń:** bez CAPTCHA, proxy, rotacji IP i podszywania się. Zablokowany sklep jest oznaczony na dashboardzie, a przebieg idzie dalej.

## Allegro (opcjonalnie, eksperymentalne)

1. Zarejestruj aplikację na https://apps.developer.allegro.pl/ (konto Allegro) i weź Client ID i Secret.
2. Wpisz je do `.env` (`ALLEGRO_CLIENT_ID`, `ALLEGRO_CLIENT_SECRET`) lub do Secrets w GitHubie pod nazwami `ALLEGRO_CLIENT_ID` i `ALLEGRO_CLIENT_SECRET` (workflow już je czyta).
3. Bot dopisze oferty Allegro dla modeli GPU/CPU: „Kup teraz”, stan „Nowy”, sprzedawca firmowy lub Super Sprzedawca.
Bez kluczy ta funkcja nie robi nic. Kod nie był testowany na żywo (brak kluczy), więc po pierwszym uruchomieniu sprawdź wynik.

## Znane ograniczenia

- Listingi nie są sortowane po cenie (część sklepów zabrania sortowania w `robots.txt`), więc bot czyta `max_pages` stron (domyślnie 3). Najtańsza pasująca oferta może leżeć dalej, a wtedy sklep jest oznaczony jako częściowy.
- Sferis i Media Markt oddają tylko pierwszą stronę wyników.
- Komputronik odpowiada 429 przy gęstych zapytaniach; ma odstęp 8 s i bywa częściowy.
- Długość karty w obudowie i wysokość chłodzenia często nie są podane w ofercie: wtedy oferta idzie do „Do weryfikacji”.
- Ceny z porównywarek (Skąpiec) służą tylko do odkrywania sklepów. Ceneo blokuje boty (CAPTCHA), więc go nie używamy.

## Testy

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Testy są offline (fixtures w `tests/fixtures/`). W repo działa też workflow „Testy” na każdy push.

## Struktura

```
watchlist.yml, shops.yml     konfiguracja
gpubot/                      config, matcher/, pricing, ranking, builds, db, scrapers/, pepper, alerting, discord, export, allegro, compare
site/                        dashboard (index.html, app.js, style.css; dane w site/data/data.json)
scripts/                     run_local.ps1, install_task.ps1
.github/workflows/           scrape.yml (co 4 h), tests.yml
tests/                       testy jednostkowe
docs/probe-report.md         raport sondy sklepów
```

## Licencja i uwaga

Projekt hobbystyczny, niekomercyjny. Ceny pochodzą z publicznych stron sklepów i mogą się różnić od aktualnych. Przed zakupem zawsze sprawdź ofertę w sklepie.
