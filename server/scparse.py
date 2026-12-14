"""Cítanie kontraktu zo Star Citizen (OCR + parser) a stavba Discord správy."""
import ctypes
import gc
import hashlib
import json
import os
import re
import statistics
import threading
import time

TEXT = {
    "sk": {
        "client": "Zadávateľ",
        "cargo": "Náklad",
        "reward": "Odmena",
        "expires": "Ponuka platí",
        "deadline": "Termín",
        "progress": "Postup",
        "all_done": "Všetko doručené",
        "pickup": "Vyzdvihnutie",
        "dropoff": "Doručenie",
        "total": "spolu",
        "taken_by": "Prepravca",
        "footer": "Prepravný list",
        "unknown": "neznáme",
    },
    "en": {
        "client": "Client",
        "cargo": "Cargo",
        "reward": "Reward",
        "expires": "Offer expires in",
        "deadline": "Deadline",
        "progress": "Progress",
        "all_done": "Everything delivered",
        "pickup": "Pickup",
        "dropoff": "Drop-off",
        "total": "total",
        "taken_by": "Hauler",
        "footer": "Shipping manifest",
        "unknown": "unknown",
    },
}



# --------------------------------------------------------------------------- OCR
_ocr_engine = None
_ocr_lock = threading.Lock()
_ocr_last = 0.0
OCR_IDLE_SECS = int(os.environ.get("SC_OCR_IDLE_SECS", "90"))   # po tomto case bez skenu uvolni model z RAM


def _release_memory():
    gc.collect()
    try:                                  # vrati uvolnenu pamat operacnemu systemu (glibc)
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:  # noqa: BLE001
        pass


def unload_if_idle():
    """Vola sa periodicky zo servera; model OCR (~300 MB) drzi v RAM len pocas aktivneho hrania."""
    global _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None and time.time() - _ocr_last > OCR_IDLE_SECS:
            _ocr_engine = None
            _release_memory()
            return True
    return False


def ocr_items(img, upscale=2.0):
    """Vrati zoznam (x, y, h, text) pre kazdy rozpoznany riadok."""
    global _ocr_engine, _ocr_last
    import numpy as np
    from PIL import Image

    with _ocr_lock:
        if _ocr_engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
        if upscale and upscale != 1:
            img = img.resize((int(img.width * upscale), int(img.height * upscale)), Image.LANCZOS)
        arr = np.array(img.convert("RGB"))[:, :, ::-1]  # RGB -> BGR
        result, _ = _ocr_engine(arr)
        del arr
        _ocr_last = time.time()
    items = []
    for box, text, _conf in result or []:
        h = box[3][1] - box[0][1]
        items.append((float(box[0][0]), float(box[0][1]), float(h), text.strip()))
    return items


# --------------------------------------------------------------------------- parser
ACTION_START = re.compile(r"^(deliver|collect|pick\s*up|transport|retrieve|return|bring)\b", re.I)
DELIVER_SCU = re.compile(r"^deliver\s+([0-9OoIl]+)\s*/\s*([0-9OoIl]+)\s*SCU\s+of\s+(.+?)\s+to\s+(.+?)\.?$", re.I)
DELIVER_ANY = re.compile(r"^deliver\s+(.+?)\s+to\s+(.+?)\.?$", re.I)
COLLECT = re.compile(r"^collect\s+(.+?)\s+from\s+(.+?)\.?$", re.I)


def _clean(s):
    """Opravy typickych OCR zamien (I/l) v znamych slovach."""
    if not s:
        return s
    s = re.sub(r"\blnd", "Ind", s)
    s = re.sub(r"\blnt\.", "Int.", s)
    return re.sub(r"\bO/(\d+)", r"0/\1", s)


def _digits(s):
    s = s.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"}))
    return int(re.sub(r"\D", "", s) or 0)


def _find(items, pattern):
    rx = re.compile(pattern, re.I)
    for it in items:
        if rx.search(it[3]):
            return it
    return None


def _same_row_value(items, label, row_tol):
    """Text vpravo od labelu na tom istom riadku."""
    if not label:
        return None
    lx, ly = label[0], label[1]
    vals = [it for it in items if abs(it[1] - ly) <= row_tol and it[0] > lx + 100 and it is not label]
    vals.sort(key=lambda it: it[0])
    return " ".join(v[3] for v in vals) or None


_STOP_WORDS = re.compile(r"^(accept\s*offer|abandon|submit|share|untrack|track|secondary\s*objectives|optional)", re.I)


def _duration_secs(txt):
    """'1h 9m' / '49m 7s' / '2d 3h' -> sekundy (None ak to nie je trvanie)."""
    if not txt:
        return None
    parts = re.findall(r"(\d+)\s*([dhms])(?![a-z])", txt.lower())
    if not parts:
        return None
    mult = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * mult[u] for n, u in parts)


def parse_contract(items):
    """Z OCR riadkov vyrobi strukturovany prepravny list (vratane postupu dorucenia)."""
    warnings = []
    if not items:
        return {"warnings": ["OCR nenašlo žiadny text."]}
    med_h = statistics.median(it[2] for it in items)
    row_tol = max(10.0, 0.6 * med_h)

    l_reward = _find(items, r"^reward$")
    l_time = _find(items, r"contract\s*(availability|deadline)")
    l_by = _find(items, r"contracted\s*by")
    l_details = _find(items, r"^details$")
    l_obj = _find(items, r"primary\s*objectives")
    # zalozka HISTORY: namiesto Reward/Contracted By je v hlavicke len stitok COMPLETED
    l_done = _find(items, r"^completed$") if l_reward is None else None
    if l_done and l_details and l_done[1] >= l_details[1] - 3 * row_tol:
        l_done = None
    history = l_done is not None

    # --- hlavicka
    reward_raw = _same_row_value(items, l_reward, row_tol)
    reward = None
    if reward_raw:
        d = re.sub(r"[^\d]", "", reward_raw)
        reward = int(d) if d else None
    if reward is None and not history:
        for it in items:
            if re.fullmatch(r"\D{0,2}\d{1,3}(?:[,. ]\d{3})+", it[3]):
                reward = int(re.sub(r"\D", "", it[3]))
                break
    time_kind = "deadline" if (l_time and re.search("deadline", l_time[3], re.I)) else "availability"
    time_text = _same_row_value(items, l_time, row_tol)
    if time_text:
        time_text = re.sub(r"(?<=[dhms])(?=\d)", " ", time_text)   # '1h9m' -> '1h 9m'
    if time_text and re.fullmatch(r"n\s*/\s*a", time_text.strip(), re.I):
        time_text = None
    client = _clean(_same_row_value(items, l_by, row_tol))

    # --- nazov kontraktu
    title = None
    anchor = l_reward or l_done
    if l_details:
        cand = [it for it in items if it[1] < l_details[1] - row_tol and it[0] >= l_details[0] - 40
                and (not anchor or it[0] < anchor[0] - 50)]
        if anchor:
            band = [it for it in cand if it[1] >= anchor[1] - 2.5 * row_tol]
            cand = band or cand
    else:
        cand = [it for it in items if not anchor or it[0] < anchor[0] - 50]
    if cand:
        cand.sort(key=lambda it: (it[1], it[0]))
        title = " ".join(c[3] for c in cand[:2] if abs(c[1] - cand[0][1]) <= 2.5 * row_tol)

    # --- objektivy (pravy stlpec)
    objectives = []
    if l_obj:
        col = [it for it in items if it[0] >= l_obj[0] - 40 and it[1] > l_obj[1] + row_tol]
        col.sort(key=lambda it: it[1])
        prev_y = None
        for it in col:
            txt = re.sub(r"^[^\w]+", "", it[3])  # OCR cita ikonku kosostvorca ako ->, >, ...
            if _STOP_WORDS.match(txt):
                break
            if prev_y is not None and it[1] - prev_y > 3.0 * med_h and not ACTION_START.match(txt):
                break  # daleko pod zoznamom objektivov = uz to nepatri k nim
            if ACTION_START.match(txt) or not objectives:
                objectives.append(txt)
            else:
                objectives[-1] += " " + txt
            prev_y = it[1]
    else:
        warnings.append("Nenašiel som sekciu PRIMARY OBJECTIVES – oblasť asi nezahŕňa pravý stĺpec.")

    pickups, dropoffs = [], []
    for obj in objectives:
        obj = _clean(re.sub(r"\s+", " ", obj).strip())
        m = DELIVER_SCU.match(obj)
        if m:
            required = _digits(m.group(2))
            delivered = min(_digits(m.group(1)), required)   # prebehnute > pozadovane = chyba OCR
            dropoffs.append({"commodity": m.group(3).strip(), "scu": required, "delivered": delivered,
                             "where": m.group(4).strip()})
            continue
        m = COLLECT.match(obj)
        if m:
            where = m.group(2).strip()
            if where not in pickups:
                pickups.append(where)
            continue
        m = DELIVER_ANY.match(obj)
        if m:
            dropoffs.append({"commodity": m.group(1).strip(), "scu": None, "delivered": None,
                             "where": m.group(2).strip()})

    cargo = {}
    for d in dropoffs:
        if d["scu"] is not None:
            cargo[d["commodity"]] = cargo.get(d["commodity"], 0) + d["scu"]
    scu_drops = [d for d in dropoffs if d["scu"]]
    total = sum(d["scu"] for d in scu_drops) if scu_drops else None
    done = sum(d["delivered"] for d in scu_drops) if scu_drops else None
    completed = bool(scu_drops) and len(scu_drops) == len(dropoffs) and all(d["delivered"] >= d["scu"] for d in scu_drops)

    if history and scu_drops:
        for d in scu_drops:          # hotovy kontrakt = vsetko doruceno
            d["delivered"] = d["scu"]
        done = total
        completed = len(scu_drops) == len(dropoffs)

    rank = name = None
    if title and " - " in title:
        rank, name = [p.strip() for p in title.split(" - ", 1)]

    if reward is None and not history:
        warnings.append("Nenašla sa odmena.")
    if not dropoffs:
        warnings.append("Nenašli sa žiadne doručenia (Deliver …).")

    return {
        "title": title, "rank": rank, "name": name, "client": client,
        "reward": reward, "availability": time_text, "time_kind": time_kind,
        "time_secs": _duration_secs(time_text),
        "pickups": pickups, "dropoffs": dropoffs, "cargo": cargo,
        "total_scu": total, "delivered_scu": done, "completed": completed,
        "history": history, "warnings": warnings,
    }


def is_sendable(m):
    return bool(m.get("dropoffs")) and (m.get("reward") is not None or bool(m.get("history")))


def signature(m):
    """Hruba identita kontraktu (odolna voci OCR sumu): nazov + odmena + rozdelenie SCU."""
    key = "|".join([(m.get("title") or "").lower(), str(m.get("reward")),
                    ",".join(str(x) for x in sorted(d["scu"] or 0 for d in m["dropoffs"]))])
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def places_key(m):
    return "|".join(sorted(d["where"].lower() for d in m["dropoffs"]))


# --------------------------------------------------------------------------- discord
def _fmt_money(n, lang):
    if n is None:
        return "?"
    s = f"{n:,}"
    return (s.replace(",", " ") if lang == "sk" else s) + " aUEC"


def _place(where):
    """'NB Int. Spaceport on microTech' -> ('NB Int. Spaceport', 'microTech')"""
    if " on " in where:
        a, b = where.rsplit(" on ", 1)
        return a.strip(), b.strip()
    return where, None


def _bar(done, total, n=10):
    k = round(n * done / total) if total else 0
    return "█" * k + "░" * (n - k)


def build_payload(m, cfg, with_image=False):
    lang = cfg.get("language", "sk")
    t = TEXT.get(lang, TEXT["sk"])
    completed = m.get("completed")

    cargo_lines = [f"**{c}** — {n} SCU" for c, n in m["cargo"].items()]
    if not cargo_lines:
        cargo_lines = [", ".join(sorted({d["commodity"] for d in m["dropoffs"]})) or t["unknown"]]
    if m.get("total_scu") and len(m["cargo"]) > 1:
        cargo_lines.append(f"{t['total']}: **{m['total_scu']} SCU**")

    drops = []
    for d in m["dropoffs"]:
        place, body = _place(d["where"])
        ok = d["scu"] is not None and d["delivered"] >= d["scu"]
        line = ("✅ " if ok else "⬜ ") + f"**{place}**" + (f" ({body})" if body else "")
        if d["scu"] is not None:
            line += f" — {d['delivered']}/{d['scu']} SCU"
        drops.append(line)

    pickups = []
    for p in m["pickups"]:
        place, body = _place(p)
        pickups.append(f"• **{place}**" + (f" ({body})" if body else ""))

    fields = [
        {"name": f"🏢 {t['client']}", "value": m.get("client") or t["unknown"], "inline": True},
        {"name": f"📦 {t['cargo']}", "value": "\n".join(cargo_lines), "inline": True},
        {"name": f"💰 {t['reward']}", "value": _fmt_money(m["reward"], lang), "inline": True},
    ]
    if m.get("total_scu"):
        pct = round(100 * m["delivered_scu"] / m["total_scu"])
        prog = f"`{_bar(m['delivered_scu'], m['total_scu'])}` **{m['delivered_scu']}/{m['total_scu']} SCU** ({pct} %)"
        if completed:
            prog += f" — {t['all_done']}"
        fields.append({"name": f"📊 {t['progress']}", "value": prog, "inline": False})
    if pickups:
        fields.append({"name": f"📍 {t['pickup']}", "value": "\n".join(pickups), "inline": False})
    fields.append({"name": f"🎯 {t['dropoff']}", "value": "\n".join(drops), "inline": False})
    if m.get("availability"):
        label = t["deadline"] if m.get("time_kind") == "deadline" else t["expires"]
        val = m["availability"]
        if m.get("time_secs"):
            val += f" (<t:{int(time.time()) + m['time_secs']}:R>)"
        fields.append({"name": f"⏱️ {label}", "value": val, "inline": True})

    footer = t["footer"]
    if cfg.get("pilot_name"):
        footer = f"{t['taken_by']}: {cfg['pilot_name']} • {footer}"

    embed = {
        "title": ("✅ " if completed else "📋 ") + (m.get("title") or "Cargo Haul"),
        "color": 0x43E08A if completed else 0x2EA8FF,
        "fields": fields,
        "footer": {"text": footer},
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if with_image:
        embed["image"] = {"url": "attachment://contract.png"}
    payload = {"username": "SC Manifest", "embeds": [embed]}
    if cfg.get("mention"):
        payload["content"] = cfg["mention"]
    return payload


def summary_lines(m, lang="sk", action=None):
    t = TEXT.get(lang, TEXT["sk"])
    lines = [m.get("title") or "?"]
    if m.get("total_scu"):
        lines.append(f"{t['progress']}: {m['delivered_scu']}/{m['total_scu']} SCU"
                     + (f" — {t['all_done']}" if m.get("completed") else ""))
    lines.append(f"{t['client']}: {m.get('client') or '?'}   {t['reward']}: {_fmt_money(m['reward'], lang)}")
    for d in m["dropoffs"]:
        mark = "✔" if d["scu"] is not None and d["delivered"] >= d["scu"] else "○"
        lines.append(f"{mark} {d['where']}" + (f" ({d['delivered']}/{d['scu']} SCU)" if d["scu"] is not None else ""))
    return lines
