# SC Manifest client (source)

Hráči používajú hotový `SCManifest.exe`, viď `../PLAYER_GUIDE.md`. Tento priečinok je zdroj klienta.

Spustenie zo zdroja (vývoj): `pip install -r requirements.txt` a `python sc_client.py`
(pri prvom spustení sa spýta na kód `SCM1-…`, alebo vlož `config.json` vedľa skriptu).
Parametre: `--image screenshot.png` (pošle na Discord), `--test-overlay`, `--reset` (zabudne spárovanie).
Konfigurácia: `%APPDATA%\SCManifest\config.json` (alebo `config.json` vedľa programu = prenosný režim), log `client.log` vedľa nej.
Hotkeys sa dajú zmeniť v `config.json` (`hotkey_scan`, `hotkey_cancel`, `hotkey_select_region`, `hotkey_toggle_frame`, `hotkey_quit`).
