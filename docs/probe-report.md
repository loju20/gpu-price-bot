# Raport sondy (etap 1b)

User-Agent: `gpu-price-bot/0.1 (hobby, non-commercial price monitor; ...)`. robots.txt respektowany, 1 zapytanie naraz, odstęp 3 s na host.

## Macierz sklep × slot (sonda slotów)
ok = HTTP 200 i widoczne dane; BLOK = HTTP 429 (limit zapytań); `-` = sklep nie ma takiej kategorii.

| Sklep | GPU | CPU | Płyta | RAM | SSD | PSU | Chłodz. | Obudowa |
|---|---|---|---|---|---|---|---|---|
| x-kom | ok | ok | ok | ok | ok | ok | ok | ok |
| al.to | ok | ok | ok | ok | ok | ok | ok | ok |
| Morele | ok | ok | ok | ok | ok | ok | ok | ok |
| Komputronik | ok | ok | ok | ok | BLOK 429 | BLOK 429 | BLOK 429 | BLOK 429 |
| Proshop | ok | ok | ok | ok | ok | ok | ok | ok |
| Sferis | ok | ok | ok | ok | ok | ok | ok | ok |
| Media Markt | ok | - | ok | ok | ok | - | - | ok |
| Neonet | ok | ok | ok | ok | ok | ok | ok | ok |

Uwagi: ItemList w JSON-LD: Morele, Sferis (30), Media Markt (12). Pozostałe: CSS/osadzony JSON; strona produktu ma JSON-LD Product (x-kom, al.to, Morele, Sferis, Neonet; Komputronik, Media Markt bez). Link do następnej strony dozwolony przez robots: x-kom, al.to, Morele, Neonet. Wskaźnik pokrycia parametrów liczy trafienia w całym HTML (także menu), więc to tylko orientacyjny filtr; rzeczywistą jakość parsowania tytułów zmierzy etap 4.

## Do ponowienia
- Komputronik: 429 po 4 zapytaniach w 3 s odstępach → w scraperze odstęp ≥ 6–8 s, ponowna sonda SSD/PSU/chłodzenie/obudowa.
- Proshop: nie znaleziono linku produktu do próbki (strona produktu do sprawdzenia w etapie 4).
- Media Markt: brak stron dla CPU, zasilaczy i chłodzenia (tylko kurowane `/e/...`).

## Media Expert i RTV Euro AGD
| Sprawdzono | Media Expert | RTV Euro AGD |
|---|---|---|
| robots.txt (uczciwy UA) | 200; `/product/`, `/search/`, `?sort=price_desc` itd. zabronione; brak zakazu botów AI | 200; brak zakazu kategorii; wyszukiwarka zabroniona; boty AI jawnie dozwolone |
| strona HTML (regulamin, listing, produkt) z uczciwym UA | 403 | 403 (listing, produkt, regulamin) |
| sitemap | 403 | 200 (indeks, kategorie, produkty) |
| feed/API/partnerzy | program partnerski przez sieć Performers, kontakt program.partnerski@me.pl; brak publicznego feedu produktowego | TradeDoubler (affiliate); brak publicznej specyfikacji feedu |

Decyzja: **pomijamy oba sklepy**. Przy uczciwym UA strony zwracają 403, a jedyna droga to obejście blokady (maskowanie UA/przeglądarką), czego nie robimy. Regulaminów nie udało się przeczytać (403). Wcześniejszy sukces headless Chromium nie jest podstawą. Opcja na przyszłość: feed z programu partnerskiego (wymaga Twojego konta u partnera/sieci; nie zakładam go).
