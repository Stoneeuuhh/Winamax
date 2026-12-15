#!/usr/bin/env python3
"""Suivi et alertes des cotes boostées Winamax (Football)."""
import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import date, timedelta
from pathlib import Path

FICHIER = Path(__file__).with_name("boosts.json")
DEBUG_DIR = Path(__file__).with_name("debug_winamax")
WINAMAX_BOOSTS_URL = "https://www.winamax.fr/paris-sportifs/sports/100000"

# Webhook par défaut (remplaçable par la variable d'environnement DISCORD_WEBHOOK)
DEFAULT_DISCORD_WEBHOOK = "https://discord.com/api/webhooks/1582396342834299042/3DdA59-EldDDdrPwpUsVAkTMf3wLirDL5HTLiGs3wfr6DF9-R185w6eaYscYi9fj2gQ4"

EXCLUSIONS_AUTRES_SPORTS = (
    "khl", "nhl", "nba", "euroligue", "eurocoupe", "betclic", "pro a",
    "rebonds", "passes décisives", "points", "sets", "jeux", "aces",
    "essais", "touchdowns", "wembanyama", "jokic", "lebron", "curry",
    "asvel", "paris basketball", "olympiakos", "virtus", "cavaliers",
    "spurs", "nuggets", "trail blazers", "arago de sète", "stade poitevin",
)


def charger() -> list[dict]:
    if not FICHIER.exists():
        return []
    return json.loads(FICHIER.read_text(encoding="utf-8-sig"))


def sauvegarder(boosts: list[dict]) -> None:
    tmp = FICHIER.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(boosts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(FICHIER)


def slugifier(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", texte.lower()).strip("-")


def est_football(match: str, pari: str) -> bool:
    texte = f"{match} {pari}".lower()
    return not any(mot in texte for mot in EXCLUSIONS_AUTRES_SPORTS)


def envoyer_notification_discord(item: dict) -> None:
    """Envoie un embed Discord pour les Super / Grosses Cotes."""
    discord_url = os.environ.get("DISCORD_WEBHOOK", "").strip() or DEFAULT_DISCORD_WEBHOOK
    if not discord_url:
        return

    est_speciale = item["type"] in ("Super Cote Boostée", "Grosse Cote Boostée")
    couleur = 0xF59E0B if est_speciale else 0xEF4444

    fields = [
        {"name": "Cote boostée", "value": f"**{item['cote_boostee']:.2f}**", "inline": True},
    ]
    if item.get("cote_avant"):
        fields.insert(0, {"name": "Cote avant", "value": f"~~{item['cote_avant']:.2f}~~", "inline": True})
    fields.append({"name": "Date du match", "value": item["date"], "inline": True})

    payload = {
        "username": "Winamax Boosts",
        "embeds": [
            {
                "title": f"🔥 {item['type']} — {item['match']}",
                "description": f"**{item['pari']}**",
                "url": WINAMAX_BOOSTS_URL,
                "color": couleur,
                "fields": fields,
            }
        ],
    }

    try:
        req = urllib.request.Request(
            discord_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "BoostsBot/1.0",
            },
            method="POST",
        )
        urllib.request.urlopen(req, timeout=10)
        print(f"  -> Embed Discord envoyé pour {item['match']}")
    except Exception as e:
        print(f"  -> Erreur envoi Discord : {e}")


def inserer_boost(boosts: list[dict], item: dict) -> tuple[bool, str]:
    jour = item.get("date") or date.today().isoformat()
    boost_id = f"{jour}-{slugifier(item['match'])}-{slugifier(item['pari'])}"[:100]
    if any(b["id"] == boost_id for b in boosts):
        return False, boost_id
    boosts.append(
        {
            "id": boost_id,
            "date": jour,
            "type": item.get("type", "Cote Boostée"),
            "match": item["match"],
            "pari": item["pari"],
            "cote_avant": item.get("cote_avant"),
            "cote_boostee": round(float(item["cote_boostee"]), 2),
            "statut": "en_attente",
            "resultat": None,
        }
    )
    return True, boost_id


def parser_cartes_dom(texte_page: str) -> list[dict]:
    lignes = [l.strip() for l in texte_page.splitlines() if l.strip()]

    occurrences = [i for i, l in enumerate(lignes) if "boost" in l.lower()]
    if len(occurrences) >= 2:
        lignes = lignes[occurrences[1] + 1 :]
    elif occurrences:
        lignes = lignes[occurrences[0] + 1 :]

    regex_horaire = re.compile(
        r"^(\d{1,2}:\d{2}|Demain\s+\d{1,2}:\d{2}|[A-Za-zÀ-ÿ]+\.?\s+\d{1,2}:\d{2})$",
        re.IGNORECASE,
    )
    regex_cote = re.compile(r"^\d+[.,]\d{2}$")

    extraits = []
    i = 0
    while i < len(lignes):
        ligne = lignes[i]
        if "Ton panier est vide" in ligne or "N°1 du Poker" in ligne:
            break

        if regex_horaire.match(ligne) and i + 4 < len(lignes):
            horaire = ligne
            match_ou_comp = lignes[i + 1]
            pari = lignes[i + 2]
            c1 = lignes[i + 3]
            c2 = lignes[i + 4]

            if regex_cote.match(c1) and regex_cote.match(c2):
                contexte_avant = " ".join(lignes[max(0, i - 2) : i]).upper()
                if "SUPER" in contexte_avant:
                    type_boost = "Super Cote Boostée"
                elif "GROSSE" in contexte_avant:
                    type_boost = "Grosse Cote Boostée"
                else:
                    type_boost = "Cote Boostée"

                jour = (
                    (date.today() + timedelta(days=1)).isoformat()
                    if horaire.lower().startswith("demain")
                    else date.today().isoformat()
                )
                if est_football(match_ou_comp, pari):
                    extraits.append(
                        {
                            "date": jour,
                            "type": type_boost,
                            "match": match_ou_comp,
                            "pari": pari,
                            "cote_avant": float(c1.replace(",", ".")),
                            "cote_boostee": float(c2.replace(",", ".")),
                        }
                    )
                i += 5
                continue
        i += 1

    return extraits


def cmd_sync(args: argparse.Namespace) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("Playwright n'est pas installé.")

    if args.debug:
        DEBUG_DIR.mkdir(exist_ok=True)

    print(f"Ouverture de {WINAMAX_BOOSTS_URL} ...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.visible)
        context = browser.new_context(locale="fr-FR", timezone_id="Europe/Paris")
        page = context.new_page()
        page.goto(WINAMAX_BOOSTS_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)

        for label in ("Tout accepter", "Continuer sans accepter", "Refuser"):
            btn = page.get_by_role("button", name=re.compile(label, re.I))
            if btn.count() > 0:
                try:
                    btn.first.click(timeout=1500)
                    page.wait_for_timeout(500)
                    break
                except Exception:
                    pass

        texte_page = page.inner_text("body")

        if args.debug:
            (DEBUG_DIR / "dom_text.txt").write_text(texte_page, encoding="utf-8")
            page.screenshot(path=str(DEBUG_DIR / "page.png"), full_page=True)

        browser.close()

    trouves = parser_cartes_dom(texte_page)
    if not trouves:
        print("0 cote boostée Football détectée.")
        return

    boosts = charger()
    ajoutes = 0
    for item in trouves:
        ok, _ = inserer_boost(boosts, item)
        if ok:
            ajoutes += 1
            avant = f" (avant {item['cote_avant']})" if item["cote_avant"] else ""
            print(f"+ [{item['type']}] {item['date']} | {item['match']} — {item['pari']} @ {item['cote_boostee']}{avant}")

            est_speciale = item["type"] in ("Super Cote Boostée", "Grosse Cote Boostée")
            if est_speciale or args.test_notif:
                envoyer_notification_discord(item)

    if ajoutes:
        sauvegarder(boosts)
    print(f"\nSynchronisation terminée : {ajoutes} nouveau(x) boost(s) enregistré(s).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Suivi des cotes boostées Winamax")
    sous = parser.add_subparsers(dest="commande", required=True)

    p = sous.add_parser("sync", help="scraper Winamax et notifier les Super/Grosses cotes")
    p.add_argument("--visible", action="store_true")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--test-notif", action="store_true", help="forcer l'envoi Discord sur tout nouveau boost")
    p.set_defaults(fonction=cmd_sync)

    args = parser.parse_args()
    args.fonction(args)


if __name__ == "__main__":
    main()
