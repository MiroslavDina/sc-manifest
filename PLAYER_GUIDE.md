# SC Manifest – návod pre hráča

Prepravný list z kontraktu v Star Citizen sa sám pošle na Discord (a ak streamuješ, aj do OBS).
Nič neinštaluješ, nepotrebuješ Python.

## Jednorazové nastavenie
1. Stiahni **SCManifest.exe** (odkaz ti dá správca) a ulož ho kamkoľvek, napríklad na plochu.
2. Dvakrát naň klikni. Windows môže ukázať modré okno „Windows chránil váš počítač“:
   klikni **Ďalšie informácie → Spustiť aj tak**. (Program nie je podpísaný, preto to ukáže.)
   Ak ho zablokuje antivírus, pridaj výnimku pre tento súbor.
3. Vlož **kód pripojenia** (začína na `SCM1-`), ktorý ti dal správca, a klikni **Pripojiť**.
   Kód je tajný a patrí len tebe.
4. V hre nastav zobrazenie na **Windowed** alebo **Fullscreen Borderless**
   (Options → Graphics). Pri úplnom fullscreene program nad hrou neuvidíš.
5. Otvor v hre kontrakt. Na obrazovke ťahaj myšou cez kontrakt: nadpis, Reward, Contracted By
   aj celé **Primary Objectives** (pravá časť okna). Oblasť sa zapamätá.

## Používanie
- **F8** – prečíta kontrakt a hneď ho pošle. Prvýkrát vznikne nový prepravný list.
  Keď niečo doručíš, otvor kontrakt (aj v karte *Accepted*) a stlač **F8** znova: ten istý list sa **aktualizuje** (postup, ✅ pri hotových miestach).
- **F7** – zmaže posledný odoslaný list (keby sa niečo zle prečítalo).
- **F9** – nová oblasť, **F10** – skryť/zobraziť rámik, **Ctrl+Shift+Q** – ukončiť program.

Program beží v pozadí bez okna. V hre uvidíš len tenký rámik okolo oblasti a krátke hlásenia.

## Keď niečo nejde
- Nič sa nedeje po F8: skús spustiť SCManifest.exe ako správca (pravý klik → Spustiť ako správca)
  alebo ho ukonči (Ctrl+Shift+Q) a spusti znova.
- „Nepodarilo sa“ / zle prečítané: oblasť zväčši (F9), nech je v nej celý kontrakt a nič iné pred ním.
- Nový kód pripojenia: zmaž `%APPDATA%\SCManifest\config.json` a spusti program znova.
- Chyby sú v `%APPDATA%\SCManifest\client.log`.
