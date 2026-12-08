# Foodland Social Publisher — Content Scanner v0.1

Testovací prototyp pre 7 mutácií. Nič nepublikuje na sociálne siete. Nemá OpenAI ani Meta integráciu; tie budú nasledovať po validácii skenera.

## Railway

1. Nahraj obsah priečinka do nového súkromného GitHub repozitára `foodland-social-publisher`.
2. V Railway importuj repozitár ako jednu službu s Dockerfile.
3. Pripoj persistentný volume na `/data` (jedna replika). SQLite je dočasné riešenie v0.1, PostgreSQL plánujeme pre produkčnú verziu.
4. Nastav premenné: `DB_PATH=/data/scanner.db`, `ADMIN_USER=admin`, `ADMIN_PASSWORD` (vlastné silné heslo aspoň 16 znakov), `MARKETS_ENABLED=SK`, `FEED_URL_SK` (presná adresa existujúceho Merchant XML), `AUTO_SCAN=true`, `SCAN_INTERVAL_SECONDS=1800`.
5. Aktivuj HTTPS doménu služby; nastav healthcheck `/health`. Dashboard na `/` chráni Basic Auth; nepoužívaj bez HTTPS.

Nedávaj privátnu URL feedu ani heslo do GitHubu. Railway PORT použije aplikácia automaticky. Ostatné mutácie zapni až po potvrdení zdrojov (`MARKETS_ENABLED=SK,CZ,...`, príslušné `FEED_URL_CZ`, `FEED_URL_PL`, `FEED_URL_HU`, `FEED_URL_AT`, `FEED_URL_EN`, `FEED_URL_VI`).

## Lokálne testovanie

Python 3.9+ bez externých balíkov: `python3 -m unittest -v`. Na lokálne spustenie nastav `ADMIN_PASSWORD`, `AUTO_SCAN=false` a spusti `python3 app.py`. Otvor `http://localhost:8080` (iba lokálny test).

## Správanie

- Prvý úspešný snapshot každého trhu/typu je baseline a nevytvára udalosti.
- Stabilné ID z Merchant XML, zmena ceny, obsahu a dostupnosti, návrat do feedu; opätovný výskyt nie je automaticky naskladnenie.
- Odmietnutie prázdnych, duplicitných alebo výrazne zmenšených produktových snapshotov (pokles o viac ako 20 %).
- Recepty a magazíny: sleduje priame odkazy na titulných výpisoch, nie úplný sitemap. Nové odkazy sú iba kandidáti, môžu zahŕňať kategórie. Pred produkciou treba overiť živý HTML parser, stránkovanie, detail článku a obrázky.
- Každý zdroj má samostatný výsledok kontroly. Kontrola robots.txt, obmedzená veľkosť a čas sťahovania. Žiadne volania Meta.
- Testy používajú syntetické dáta; živé zdroje a Railway neboli otestované v tomto prostredí.

## Ďalšia etapa

Overiť živý import a počet SK produktov (audit 2 425), doplniť úplnú detekciu a metadáta redakčného obsahu, schvaľovanie, AI texty, plánovanie a Meta integráciu. Nezapínať automatické publikovanie, kým neprejdú akceptačné testy.
