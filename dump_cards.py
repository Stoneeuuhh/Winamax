from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(locale="fr-FR")
    page.goto("https://www.winamax.fr/paris-sportifs/sports/100000", wait_until="domcontentloaded")
    page.wait_for_timeout(4500)
    txt = page.inner_text("body")
    idx = txt.upper().find("BOOST")
    # On saute la première occurrence dans le menu gauche pour aller aux cartes
    idx2 = txt.upper().find("BOOST", idx + 20)
    print(txt[idx2:idx2+3500])
    browser.close()
