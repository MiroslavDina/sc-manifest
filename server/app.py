"""SC Manifest server: príjem výrezu z klienta -> OCR -> Discord + overlay pre OBS."""
import asyncio
import difflib
import io
import json
import logging
import os
import re
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from PIL import Image

import db
import scparse

log = logging.getLogger("scmanifest")
logging.basicConfig(level=logging.INFO)

STATIC = Path(__file__).resolve().parent / "static"
DRY_RUN = os.environ.get("SC_DRY_RUN") == "1"       # bez posielania na Discord (testovanie)
MAX_BYTES = 6 * 1024 * 1024
MAX_PIXELS = 12_000_000
MIN_SCAN_INTERVAL = 1.5

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.on_event("startup")
async def _ocr_janitor():
    """Kazdych 30 s skontroluje, ci OCR model nestoji nevyuzity, a uvolni ho z pamate."""
    async def loop():
        while True:
            await asyncio.sleep(30)
            if await asyncio.get_running_loop().run_in_executor(None, scparse.unload_if_idle):
                log.info("OCR model uvolneny z pamate (necinnost)")
    asyncio.create_task(loop())

last_scan = {}        # user_id -> ts
subs = {}             # overlay_token -> set[asyncio.Queue]
ocr_sem = asyncio.Semaphore(1)   # slabý server: jedno OCR naraz


# ------------------------------------------------------------------ helpers
def auth(authorization):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Chýba token.")
    u = db.get_by_api(authorization[7:].strip())
    if not u:
        raise HTTPException(401, "Neplatný token.")
    return u


def _ocr_job(img):
    factor = 2.0 if img.width < 1100 else 1.0
    return scparse.parse_contract(scparse.ocr_items(img, factor))


def card_from_payload(payload):
    e = payload["embeds"][0]
    return {
        "type": "manifest",
        "title": e["title"],
        "color": "#%06x" % e["color"],
        "fields": [{"name": f["name"], "lines": re.sub(r"\s*\(<t:\d+:R>\)", "", f["value"]).replace("**", "").replace("`", "").split("\n"),
                    "inline": f.get("inline", False)} for f in e["fields"]],
        "footer": e["footer"]["text"],
    }


def broadcast(overlay_token, event):
    for q in list(subs.get(overlay_token, ())):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass


def _similar(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def find_previous(u, m):
    """Najde uz odoslanu spravu k tomuto kontraktu (ak ide o ten isty a nie novy rovnaky)."""
    sig, key = scparse.signature(m), scparse.places_key(m)
    done = m.get("delivered_scu") or 0
    best = None
    for c in db.manifest_candidates(u["id"], sig):          # od najnovsieho
        score = _similar(key, c["places"])
        if score < 0.85:
            continue
        if done < c["delivered"]:
            continue                                         # postup klesol -> iny (rovnaky) kontrakt
        if c["completed"] and (not m.get("completed") or time.time() - c["updated"] > 1800):
            continue                                         # stary splneny, tento je novy
        if best is None or score > best[0] + 1e-9:           # pri zhode vyhra novsi
            best = (score, c)
    return best[1] if best else None


def merge_history(u, m):
    """HISTORY zalozka nema odmenu ani zadavatela: doplnime ich z listu, ktory sme uz posielali.
    Vrati (m, None) alebo (None, 'unchanged') ak je uz oznaceny ako splneny."""
    key = scparse.places_key(m)
    base = None
    for c in db.manifest_recent(u["id"]):
        if not c.get("data") or _similar(key, c["places"]) < 0.85:
            continue
        if c["completed"]:
            return None, "unchanged"
        base = c
        break
    if not base:
        return m, None                     # poslem aspon to, co zo zalozky vidno
    old = json.loads(base["data"])
    for d in old["dropoffs"]:
        if d["scu"] is not None:
            d["delivered"] = d["scu"]
    old.update(completed=True, delivered_scu=old.get("total_scu"), availability=None, time_secs=None, history=False)
    return old, None


async def _discord(method, url, **kw):
    async with httpx.AsyncClient(timeout=15) as c:
        return await c.request(method, url, **kw)


async def publish(u, m):
    """Posle novy prepravny list, alebo upravi uz odoslany (postup dorucenia). Vrati 'posted'/'updated'."""
    payload = scparse.build_payload(m, u)
    prev = find_previous(u, m)
    hook = u["webhook_url"]
    action, message_id = "posted", None
    if DRY_RUN:
        log.info("DRY RUN %s %s: %s", u["name"], "PATCH" if prev else "POST", json.dumps(payload, ensure_ascii=False)[:200])
        if prev:
            action, message_id = "updated", prev["message_id"]
        else:
            message_id = f"dry-{int(time.time() * 1000)}"
    else:
        if prev:
            edit = {"embeds": payload["embeds"]}
            r = await _discord("PATCH", f"{hook}/messages/{prev['message_id']}", json=edit)
            if r.status_code < 300:
                action, message_id = "updated", prev["message_id"]
            elif r.status_code == 404:                 # sprava medzitym zmazana
                prev = None
            else:
                raise HTTPException(502, f"Discord odmietol úpravu ({r.status_code}).")
        if not prev:
            r = await _discord("POST", hook, params={"wait": "true"}, json=payload)
            if r.status_code >= 300:
                log.warning("Discord %s pre %s: %s", r.status_code, u["name"], r.text[:200])
                raise HTTPException(502, f"Discord odmietol správu ({r.status_code}). Skontroluj webhook.")
            message_id = r.json()["id"]
    done = m.get("delivered_scu") or 0
    if prev:
        db.manifest_update(prev["id"], done, m.get("completed"), json.dumps(m))
    else:
        db.manifest_add(u["id"], scparse.signature(m), scparse.places_key(m), message_id, done,
                        m.get("total_scu") or 0, m.get("completed"), json.dumps(m))
    broadcast(u["overlay_token"], card_from_payload(payload))
    return action


# ------------------------------------------------------------------ API
@app.post("/api/scan")
async def scan(file: UploadFile = File(...), authorization: str | None = Header(None)):
    """Precita vyrez a rovno ho odosle (novy list alebo aktualizacia existujuceho)."""
    u = auth(authorization)
    now = time.time()
    if now - last_scan.get(u["id"], 0) < MIN_SCAN_INTERVAL:
        raise HTTPException(429, "Príliš rýchlo, počkaj chvíľu.")
    last_scan[u["id"]] = now

    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Obrázok je príliš veľký.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(413, "Obrázok má príliš veľa pixelov.")
        img.load()
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Neplatný obrázok.")

    async with ocr_sem:
        m = await asyncio.get_running_loop().run_in_executor(None, _ocr_job, img)
    if not scparse.is_sendable(m):
        return JSONResponse({"ok": False, "warnings": m.get("warnings", [])}, status_code=422)
    if m.get("history"):
        m, same = merge_history(u, m)
        if same:
            return {"ok": True, "action": "unchanged", "completed": True,
                    "summary": ["Kontrakt je už označený ako splnený."]}
    action = await publish(u, m)
    return {"ok": True, "action": action, "completed": bool(m.get("completed")),
            "summary": scparse.summary_lines(m, u["language"])}


@app.get("/api/me")
async def me(authorization: str | None = Header(None)):
    """Used by the client to verify the pairing code."""
    u = auth(authorization)
    return {"ok": True, "name": u["name"], "language": u["language"]}


@app.post("/api/undo")
async def undo(authorization: str | None = Header(None)):
    """Zmaze posledny odoslany prepravny list z Discordu."""
    u = auth(authorization)
    last = db.manifest_last(u["id"])
    if not last:
        raise HTTPException(404, "Nie je čo zmazať.")
    if not DRY_RUN:
        r = await _discord("DELETE", f"{u['webhook_url']}/messages/{last['message_id']}")
        if r.status_code >= 300 and r.status_code != 404:
            raise HTTPException(502, f"Discord odmietol zmazanie ({r.status_code}).")
    db.manifest_delete(last["id"])
    return {"ok": True}


@app.post("/api/test")
async def test_overlay(authorization: str | None = Header(None)):
    """Ukáže vzorovú kartu v OBS (bez Discordu) – na nastavenie pozície/veľkosti."""
    u = auth(authorization)
    sample = {"title": "Rookie Rank - Extra Small Cargo Haul", "client": "Covalex Independent Contractors",
              "reward": 61500, "availability": None, "time_kind": "deadline", "time_secs": None,
              "pickups": ["Port Tressler"],
              "dropoffs": [{"commodity": "Titanium", "scu": 3, "delivered": 0, "where": "NB Int. Spaceport on microTech"},
                           {"commodity": "Titanium", "scu": 4, "delivered": 4,
                            "where": "Sakura Sun Goldenrod Workcenter on microTech"}],
              "cargo": {"Titanium": 7}, "total_scu": 7, "delivered_scu": 4, "completed": False}
    broadcast(u["overlay_token"], card_from_payload(scparse.build_payload(sample, u)))
    return {"ok": True}


# ------------------------------------------------------------------ overlay pre OBS
@app.get("/overlay/{token}")
async def overlay(token: str):
    if not db.get_by_overlay(token):
        raise HTTPException(404)
    return FileResponse(STATIC / "overlay.html", headers={"Cache-Control": "no-store"})


@app.get("/events/{token}")
async def events(token: str, request: Request):
    if not db.get_by_overlay(token):
        raise HTTPException(404)
    q = asyncio.Queue(maxsize=20)
    subs.setdefault(token, set()).add(q)

    async def gen():
        try:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            subs.get(token, set()).discard(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/healthz")
async def healthz():
    return {"ok": True}
