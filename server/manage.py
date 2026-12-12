#!/usr/bin/env python3
"""Správa hráčov.  Príklady:
  python manage.py add mellon1986 --webhook https://discord.com/api/webhooks/ID/TOKEN
  python manage.py list
  python manage.py show mellon1986
  python manage.py set-webhook mellon1986 URL
  python manage.py rotate mellon1986 api|overlay
  python manage.py disable|enable|remove mellon1986
"""
import argparse
import base64
import json
import os
import sys

import db

PUBLIC_URL = os.environ.get("SC_PUBLIC_URL", "http://localhost:8787").rstrip("/")


def pairing_code(u):
    """One-line code the player pastes into the Windows client (url + api token)."""
    raw = json.dumps({"u": PUBLIC_URL, "t": u["api_token"]}, separators=(",", ":")).encode()
    return "SCM1-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def show(u):
    print(f"\nHráč: {u['name']}   (webhook: ...{u['webhook_url'][-6:]}, jazyk: {u['language']}, "
          f"{'aktívny' if u['enabled'] else 'ZAKÁZANÝ'})")
    print("\n1) OBS: Zdroj → Browser (prehliadač), URL:")
    print(f"   {PUBLIC_URL}/overlay/{u['overlay_token']}?seconds=20&pos=tr&scale=1")
    print("   Šírka 1920, výška 1080, nič iné netreba (pozadie je priehľadné).")
    print("\n2) KÓD PRIPOJENIA pre hráča (TAJNÝ, patrí len jemu) – vloží ho do SCManifest.exe pri prvom spustení:")
    print(f"   {pairing_code(u)}")
    print("\n   (Pre verziu so Pythonom: config.json)")
    print("   " + json.dumps({"server_url": PUBLIC_URL, "api_token": u["api_token"]}))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("name"); p.add_argument("--webhook", required=True)
    p.add_argument("--lang", default="sk"); p.add_argument("--mention", default="")
    sub.add_parser("list")
    for c in ("show", "remove", "disable", "enable"):
        sub.add_parser(c).add_argument("name")
    p = sub.add_parser("set-webhook"); p.add_argument("name"); p.add_argument("url")
    p = sub.add_parser("rotate"); p.add_argument("name"); p.add_argument("which", choices=["api", "overlay"])
    a = ap.parse_args()
    try:
        if a.cmd == "add":
            show(db.add_user(a.name, a.webhook, a.lang, a.mention))
        elif a.cmd == "list":
            for u in db.list_users():
                print(f"{u['id']:>3}  {u['name']:<20} {'on ' if u['enabled'] else 'OFF'} {u['language']}")
        elif a.cmd == "show":
            u = db.get_by_name(a.name) or sys.exit("Taký hráč neexistuje.")
            show(u)
        elif a.cmd == "set-webhook":
            print("OK" if db.update(a.name, webhook_url=a.url) else "Taký hráč neexistuje.")
        elif a.cmd == "rotate":
            u = db.rotate(a.name, a.which) or sys.exit("Taký hráč neexistuje.")
            show(u)
        elif a.cmd in ("disable", "enable"):
            print("OK" if db.update(a.name, enabled=int(a.cmd == "enable")) else "Taký hráč neexistuje.")
        elif a.cmd == "remove":
            print("OK" if db.remove(a.name) else "Taký hráč neexistuje.")
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Chyba: {e}")


if __name__ == "__main__":
    main()
