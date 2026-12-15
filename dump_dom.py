from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(locale="fr-FR")
    page.goto("https://www.winamax.fr/paris-sportifs/sports/100000", wait_until="domcontentloaded")
    page.wait_for_timeout(4500)
    print(page.inner_text("body")[:4000])
    browser.close()
