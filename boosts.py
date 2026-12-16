#!/usr/bin/env python3
"""Suivi et alertes des cotes boostées Winamax (Football)."""
import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FICHIER = Path(__file__).with_name("boosts.json")
DEBUG_DIR = Path(__file__).with_name("debug_winamax")
WINAMAX_BOOSTS_URL = "https://www.winamax.fr/paris-sportifs/sports/100000"

DEFAULT_DISCORD_WEBHOOK = "https://discord.com/api/webhooks/1582396342834299042/3DdA59-EldDDdrPwpUsVAkTMf3wLirDL5HTLiGs3wfr6DF9-R185w6eaYscYi9fj2gQ4"

EXCLUSIONS_AUTRES_SPORTS = (
    "khl", "nhl", "nba", "euroligue", "eurocoupe", "betclic", "pro a",
    "rebonds", "passes décisives", "points", "sets", "jeux", "aces",
    "essais", "touchdowns", "wembanyama", "jokic", "lebron", "curry",
    "asvel", "paris basketball", "olympiakos", "virtus", "cavaliers",
    "spurs", "nuggets", "trail blazers", "arago de sète", "stade poitevin",
)


def get_paris_tz() -> timezone:
    now_utc = datetime.now(timezone.utc)
    annee = now_utc.year
    debut_ete = datetime(annee, 3, 31, 1, tzinfo=timezone.utc)
    debut_ete -= timedelta(days=(debut_ete.weekday() + 1) % 7)
    fin_ete = datetime(annee, 10, 31, 1, tzinfo=timezone.utc)
    fin_ete -= timedelta(days=(fin_ete.weekday() + 1) % 7)
    return timezone(timedelta(hours=2 if debut_ete <= now_utc < fin_ete else 1))


PARIS_TZ = get_paris_tz()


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


def parser_horaire_match(horaire_str: str) -> tuple[str, str, int | None]:
    maintenant = datetime.now(PARIS_TZ)
    h_clean = horaire_str.strip()

    m_demain = re.match(r"^Demain\s+(\d{1,2}):(\d{2})$", h_clean, re.I)
    if m_demain:
        hh, mm = int(m_demain.group(1)), int(m_demain.group(2))
        dt = (maintenant + timedelta(days=1)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        return dt.date().isoformat(), f"Demain à {hh:02d}h{mm:02d}", int(dt.timestamp())

    m_hhmm = re.match(r"^(\d{1,2}):(\d{2})$", h_clean)
    if m_hhmm:
        val1, val2 = int(m_hhmm.group(1)), int(m_hhmm.group(2))
        if val1 >= 24:
            dt = maintenant + timedelta(minutes=val1, seconds=val2)
            return dt.date().isoformat(), dt.strftime("%Hh%M"), int(dt.timestamp())
        dt = maintenant.replace(hour=val1, minute=val2, second=0, microsecond=0)
        # Un match commencé depuis moins de 3h reste daté d'aujourd'hui
        if dt < maintenant - timedelta(hours=3):
            dt += timedelta(days=1)
        return dt.date().isoformat(), f"{val1:02d}h{val2:02d}", int(dt.timestamp())

    m_jour = re.match(r"^(lun|mar|mer|jeu|ven|sam|dim)[a-z]*\.?\s+(\d{1,2}):(\d{2})$", h_clean, re.I)
    if m_jour:
        cible = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"].index(m_jour.group(1).lower())
        hh, mm = int(m_jour.group(2)), int(m_jour.group(3))
        dt = maintenant + timedelta(days=(cible - maintenant.weekday()) % 7)
        dt = dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return dt.date().isoformat(), f"{hh:02d}h{mm:02d}", int(dt.timestamp())

    return maintenant.date().isoformat(), h_clean, None


def envoyer_notification_discord(item: dict) -> None:
    """Envoie un embed Discord uniquement pour les Super / Grosses Cotes."""
    discord_url = os.environ.get("DISCORD_WEBHOOK", "").strip() or DEFAULT_DISCORD_WEBHOOK
    if not discord_url:
        return

    cote_b = item["cote_boostee"]
    cote_a = item.get("cote_avant")
    if cote_a and cote_a > 0:
        gain_pct = round(((cote_b - cote_a) / cote_a) * 100)
        bloc_cote = f"~~{cote_a:.2f}~~  ➔  **`{cote_b:.2f}`** *(+{gain_pct}%)*"
    else:
        bloc_cote = f"**`{cote_b:.2f}`**"

    ts = item.get("timestamp")
    if ts:
        bloc_heure = f"<t:{ts}:t> ({item.get('heure', '')})"
        bloc_restant = f"⏳ **<t:{ts}:R>**"
    else:
        bloc_heure = item.get("heure") or item["date"]
        bloc_restant = "⏳ Avant coup d'envoi"

    fields = [
        {"name": "📈 Cote Boostée", "value": bloc_cote, "inline": True},
        {"name": "🕒 Coup d'envoi", "value": bloc_heure, "inline": True},
        {"name": "⏱️ Temps restant", "value": bloc_restant, "inline": True},
    ]
    if item.get("parieurs") is not None:
        fields.append({
            "name": "👥 Parieurs",
            "value": f"**{item['parieurs']:,}**".replace(",", " "),
            "inline": True,
        })

    payload = {
        "username": "Winamax Boosts",
        "content": f"@everyone 🚨 **{item['type'].upper()}** • `{item['match']}`",
        "allowed_mentions": {"parse": ["everyone"]},
        "embeds": [
            {
                "author": {
                    "name": f"⚽ WINAMAX • {item['type'].upper()}",
                    "url": WINAMAX_BOOSTS_URL,
                },
                "title": f"🏟️  {item['match']}",
                "url": WINAMAX_BOOSTS_URL,
                "description": f"> 🎯 **{item['pari']}**\n\u200b",
                "color": 0xF59E0B,
                "fields": fields,
                "footer": {
                    "text": f"Match du {item['date']} • Clique sur le titre pour ouvrir Winamax",
                },
                "timestamp": datetime.now(PARIS_TZ).isoformat(),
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


def inserer_ou_maj_boost(boosts: list[dict], item: dict) -> tuple[bool, bool, str]:
    """Retourne (est_nouveau, est_modifie, boost_id)."""
    jour = item.get("date") or datetime.now(PARIS_TZ).date().isoformat()
    boost_id = f"{jour}-{slugifier(item['match'])}-{slugifier(item['pari'])}"[:100]

    for b in boosts:
        meme_cote = (
            slugifier(b["match"]) == slugifier(item["match"])
            and slugifier(b["pari"]) == slugifier(item["pari"])
            and abs((date.fromisoformat(b["date"]) - date.fromisoformat(jour)).days) <= 6
        )
        if meme_cote:
            if item.get("parieurs") is not None and b.get("parieurs") != item["parieurs"]:
                b["parieurs"] = item["parieurs"]
                return False, True, b["id"]
            return False, False, b["id"]

    boosts.append(
        {
            "id": boost_id,
            "date": jour,
            "heure": item.get("heure"),
            "type": item.get("type", "Cote Boostée"),
            "match": item["match"],
            "pari": item["pari"],
            "cote_avant": item.get("cote_avant"),
            "cote_boostee": round(float(item["cote_boostee"]), 2),
            "parieurs": item.get("parieurs"),
            "statut": "en_attente",
            "resultat": None,
        }
    )
    return True, True, boost_id


def parser_nb_parieurs(lignes: list[str], meta: str) -> int | None:
    """Extrait le nombre de parieurs (ex: '452', '1 245', '2.3k', '1 245 parieurs')."""
    regex_parieurs = re.compile(
        r"^(?:👥\s*)?(\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?\s*k?)(?:\s*parieurs?)?$",
        re.IGNORECASE,
    )
    for l in lignes:
        clean = l.strip()
        if re.match(r"^\d+[.,]\d{2}$", clean) or ":" in clean:
            continue
        m = regex_parieurs.match(clean)
        if m:
            val = m.group(1).lower().replace("\u00a0", "").replace("\u202f", "").replace(" ", "").replace(",", ".")
            try:
                if val.endswith("k"):
                    return int(float(val[:-1]) * 1000)
                return int(float(val))
            except ValueError:
                continue

    m_meta = re.search(r"(\d[\d\s\u00a0]*)\s*parieurs?", meta, re.IGNORECASE)
    if m_meta:
        try:
            return int(re.sub(r"\s+", "", m_meta.group(1)))
        except ValueError:
            pass
    return None


def extraire_cartes_js(page) -> list[dict]:
    """Inspecte chaque carte dans le DOM (texte + badges + nombre de parieurs)."""
    cartes_brutes = page.evaluate("""() => {
        const results = [];
        const allNodes = Array.from(document.querySelectorAll('div, section, article'));
        const seen = new Set();

        for (const el of allNodes) {
            const text = (el.innerText || '').trim();
            const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
            if (lines.length < 5 || lines.length > 10) continue;
            const odds = lines.filter(l => /^\\d+[.,]\\d{2}$/.test(l));
            if (odds.length !== 2) continue;
            if (el.querySelectorAll('button').length > 4) continue;

            const key = lines.join('|');
            if (seen.has(key)) continue;
            seen.add(key);

            const scope = el.parentElement || el;
            const metaParts = [
                scope.className || '',
                ...Array.from(scope.querySelectorAll('img, svg, [aria-label], [alt], [title]')).map(
                    n => [n.getAttribute('alt'), n.getAttribute('aria-label'), n.getAttribute('title'), n.className].filter(Boolean).join(' ')
                )
            ];
            results.push({
                lines,
                meta: metaParts.join(' ').toLowerCase()
            });
        }
        return results;
    }""")

    regex_horaire = re.compile(
        r"^(\d{1,2}:\d{2}|Demain\s+\d{1,2}:\d{2}|[A-Za-zÀ-ÿ]+\.?\s+\d{1,2}:\d{2})$",
        re.IGNORECASE,
    )
    regex_cote = re.compile(r"^\d+[.,]\d{2}$")
    regex_compteur = re.compile(r"^\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?\s*k?(?:\s*parieurs?)?$", re.I)

    extraits = []
    deja_vues: list[set[str]] = []
    # Les blocs les plus petits d'abord, pour ignorer les parents d'une carte déjà lue
    for c in sorted(cartes_brutes, key=lambda c: len(c["lines"])):
        lignes = c["lines"]
        meta = c["meta"]

        if any(vue <= set(lignes) for vue in deja_vues):
            continue

        cotes = [float(x.replace(",", ".")) for x in lignes if regex_cote.match(x)]
        horaires = [x for x in lignes if regex_horaire.match(x)]
        parieurs = parser_nb_parieurs(lignes, meta)

        textes = [
            x for x in lignes
            if not regex_cote.match(x)
            and not regex_horaire.match(x)
            and not regex_compteur.match(x)
            and "cote boost" not in x.lower()
        ]

        if len(cotes) < 2 or not horaires or len(textes) < 2:
            continue

        match_ou_comp = textes[0]
        pari = " — ".join(textes[1:])
        if not est_football(match_ou_comp, pari):
            continue

        tout_texte = f"{' '.join(lignes).lower()} {meta}"
        # Une vraie cote boostée est signalée comme telle et dépasse l'ancienne
        if "boost" not in tout_texte or cotes[1] <= cotes[0]:
            continue

        if "super" in tout_texte:
            type_boost = "Super Cote Boostée"
        elif "grosse" in tout_texte:
            type_boost = "Grosse Cote Boostée"
        else:
            type_boost = "Cote Boostée"

        deja_vues.append(set(lignes))
        jour, heure_fmt, ts = parser_horaire_match(horaires[0])
        extraits.append(
            {
                "date": jour,
                "heure": heure_fmt,
                "timestamp": ts,
                "type": type_boost,
                "match": match_ou_comp,
                "pari": pari,
                "cote_avant": cotes[0],
                "cote_boostee": cotes[1],
                "parieurs": parieurs,
            }
        )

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

        trouves = extraire_cartes_js(page)

        if args.debug:
            (DEBUG_DIR / "cartes_debug.json").write_text(
                json.dumps(trouves, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            page.screenshot(path=str(DEBUG_DIR / "page.png"), full_page=True)

        browser.close()

    if not trouves:
        print("0 cote boostée Football détectée.")
        return

    boosts = charger()
    ajoutes = 0
    modifies = False
    for item in trouves:
        est_nouveau, est_modifie, _ = inserer_ou_maj_boost(boosts, item)
        if est_modifie:
            modifies = True
        if est_nouveau:
            ajoutes += 1
            avant = f" (avant {item['cote_avant']})" if item["cote_avant"] else ""
            nb_p = f" | 👥 {item['parieurs']} parieurs" if item.get("parieurs") is not None else ""
            print(
                f"+ [{item['type']}] {item['date']} {item['heure']} | "
                f"{item['match']} — {item['pari']} @ {item['cote_boostee']}{avant}{nb_p}"
            )

            est_speciale = item["type"] in ("Super Cote Boostée", "Grosse Cote Boostée")
            if est_speciale or args.test_notif:
                envoyer_notification_discord(item)

    if modifies:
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
