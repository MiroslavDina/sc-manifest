# SC Manifest

Star Citizen hauling contract -> shipping manifest on Discord (+ live card in OBS).

```
Hráč (Windows)                    Tvoj Ubuntu server                       Výstupy
SCManifest.exe --F8, výrez-->  OCR + parser + používatelia  --> Discord webhook (nový list / úprava postupu)
(bez Pythonu)                  FastAPI, pm2, nginx          --> OBS Browser Source (živá karta)
```
Žiadny Discord bot netreba, posiela sa cez webhook (v Developer Portali nič nenastavuješ).
Existujúce boty (CyraNyx, Plex bot) sa nijako nemenia.

Obsah: `server/` (Python, beží na Ubuntu pod pm2), `client/` (zdroj Windows klienta), `.github/workflows/` (automatický build `SCManifest.exe`),
`PLAYER_GUIDE.md` (návod pre hráčov, pošli im ho).

## 1. Server

Nový priečinok, vlastný pm2 proces `sc-manifest`; nič iné sa nemení.
```bash
cd ~ && unzip sc-manifest-v2.zip && cd sc-manifest/server
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
```
Uprav priamo `ecosystem.config.js` (názov musí zostať takýto, inak pm2 súbor spustí ako obyčajný skript): `TVOJ_USER` a `SC_PUBLIC_URL` (tvoja doména, s `https://`). Potom:
```bash
mkdir -p ~/sc-manifest/data && chmod 700 ~/sc-manifest/data
pm2 start ecosystem.config.js
pm2 logs sc-manifest --lines 20
pm2 save
```
`pm2 save` uloží aj zoznam tvojich ostatných procesov (nezmení ich). Pamäť: OCR si berie cca 300-500 MB RAM; proces sa pri 1 GB reštartuje.

### Nginx + HTTPS
Hráči sa pripájajú z internetu, takže potrebuješ doménu s HTTPS (A záznam na tvoju verejnú IP a porty 80/443 na server, alebo Cloudflare Tunnel).
**Pozor:** reload nginxu na chvíľu zasiahne tvoje bežiace weby. Reload je plynulý (nezhodí spojenia), ale spúšťaj ho vedome.
- Nginx priamo na hostiteľovi: skopíruj `nginx-sc-manifest.conf` do `/etc/nginx/sites-available/`, zmeň doménu, povoľ,
  `sudo nginx -t && sudo systemctl reload nginx`, potom `sudo certbot --nginx -d sc.tvoja-domena.sk`.
- Nginx v Dockeri (tvoj prípad): pridaj `server` blok do `nginx/default.conf` a v `proxy_pass` použi LAN IP servera (rovnako ako pri Plexe),
  napr. `proxy_pass http://192.168.1.59:8787;`. V `ecosystem.config.js` zmeň `--host 127.0.0.1` na `--host 0.0.0.0`
  (kontajner sa na `127.0.0.1` hostiteľa nedostane). Port 8787 nesmie byť presmerovaný na internet, verejne vedie len 80/443 cez nginx.
  Certifikát: `sudo certbot certonly --webroot -w <priečinok nginx/sites> -d sc.tvoja-domena.sk`. Nginx musí mať `proxy_buffering off` (živý overlay).

Kontrola: `curl https://sc.tvoja-domena.sk/healthz` vráti `{"ok":true}`.
Server sa o 22:30 vypína a o 07:00 zapína, mimo toho overlay ani odosielanie nefungujú (stav sa drží v SQLite, po štarte všetko pokračuje).

## 2. Windows klient (.exe) cez GitHub Actions

Python na to nepotrebuješ ty ani hráči. Build robí GitHub (Windows runner).
```bash
cd ~/sc-manifest            # koreň rozbaleného balíka
git init -b main
git add .
git commit -m "Initial SC Manifest"
git remote add origin git@github.com:TVOJ_UCET/sc-manifest.git
git push -u origin main
```
`.gitignore` je pripravený, takže `config.json`, databáza a `.env` sa nikdy nenahrajú.
Zostavenie `SCManifest.exe`:
```bash
git tag v2.1.0
git push origin v2.1.0
```
Po ~2 minútach nájdeš `SCManifest.exe` v **GitHub → Releases** (a aj v Actions → Artifacts). Ručný build bez tagu: Actions → *Build Windows client* → *Run workflow*.
- **Verejný repozitár:** hráčom pošleš priamy odkaz na Release.
- **Súkromný repozitár:** `.exe` stiahneš ty a pošleš ho hráčom (Discord, Nextcloud).
Alternatíva bez GitHubu: na Windows PC spusti `client\build_exe.bat`, výsledok je `client\dist\SCManifest.exe`.

Poznámka: `.exe` nie je podpísaný, takže Windows SmartScreen ukáže varovanie (návod v `PLAYER_GUIDE.md`) a niektoré antivírusy môžu
súbor falošne označiť. Pomáha vydávať vždy rovnaký súbor z Releases a hráčom to povedať vopred.

## 3. Pridanie hráča

1. Discord: kanál -> Upraviť kanál -> Integrácie -> Webhooky -> Nový webhook -> Kopírovať URL.
   Všetci hráči môžu používať ten istý webhook (spoločný kanál), alebo každý svoj.
2. Na serveri:
```bash
cd ~/sc-manifest/server
export SC_PUBLIC_URL=https://sc.tvoja-domena.sk SC_DATA_DIR=$HOME/sc-manifest/data
./venv/bin/python manage.py add petko --webhook https://discord.com/api/webhooks/ID/TOKEN
```
Vypíše **URL pre OBS** (ak streamuje) a **kód pripojenia** `SCM1-…`. Hráčovi pošleš `SCManifest.exe`, `PLAYER_GUIDE.md` a jeho kód.
Ďalšie príkazy: `list`, `show <meno>`, `set-webhook`, `rotate <meno> api|overlay` (keď token unikol), `disable|enable|remove`.
Meno z `add` sa zobrazí v pätičke správy ako „Prepravca“.

## 4. OBS (len ak hráč streamuje)
Zdroje -> + -> **Browser** -> URL z `manage.py`, šírka 1920, výška 1080. Parametre v URL: `seconds=20` (0 = zostane), `pos=tr|tl|br|bl`, `scale=1`.
Karta sa ukáže po každom F8. Test: spusti `SCManifest.exe --test-overlay` z príkazového riadku v priečinku s `.exe`.

## Aktualizácia
Server: nahraj nové súbory, potom `pm2 restart sc-manifest`. Klient: nový tag (`v2.1.1`) -> nový `.exe`; hráči prepíšu starý súbor (nastavenie zostane v `%APPDATA%\SCManifest`).

## Ako sa sleduje postup
Server si pamätá odoslané správy (`users.db`). Ten istý kontrakt pozná podľa názvu, odmeny, rozdelenia SCU a podobnosti miest doručenia
(znesie drobné OCR chyby) a pri ďalšom F8 upraví pôvodnú správu (`PATCH` cez webhook). Nový kontrakt s rovnakými údajmi sa pozná podľa toho,
že postup klesol, alebo že starý je už splnený. Ak správu na Discorde zmažeš ručne, ďalšie F8 pošle novú.
