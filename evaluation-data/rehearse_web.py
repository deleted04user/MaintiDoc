"""Exercise the running Streamlit app from a browser with isolated demo accounts."""
import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from playwright.sync_api import expect, sync_playwright


def run(url, keys, photo, browser_path=None, persisted_only=False, revision=None, prior=None):
    results = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path)
        page = browser.new_page(viewport={"width": 1400, "height": 1050})
        page.set_default_timeout(120_000)
        page.goto(url)

        def login(name):
            page.get_by_label("Compte").fill(name)
            page.get_by_label("Clé personnelle").fill(keys[name])
            page.get_by_role("button", name="Connexion", exact=True).click()
            expect(page.get_by_role("heading", name="Diagnostic documentaire")).to_be_visible(timeout=120_000)

        def ask(question):
            page.get_by_label("Question sur le SAN").fill(question)
            page.get_by_role("button", name="Interroger le manuel").click()

        def seen(fragment):
            expect(page.get_by_text(fragment, exact=False).first).to_be_visible(timeout=120_000)

        def passed(name):
            results[name] = True
            print(f"Passed {name}", flush=True)

        def ticket_fingerprint():
            title = page.get_by_text(re.compile(r"^Vérification documentaire AL-01 · [0-9a-f]{8}$"))
            description = page.get_by_text(re.compile(r"Demande du technicien\s+Prépare un ticket"))
            expect(title).to_have_count(1)
            expect(description).to_have_count(1)
            return sha256(f"{title.inner_text()}\n{description.inner_text()}".encode()).hexdigest()

        def revision_check():
            marker = {"1.0": "BALISE-AURORE", "2.0": "BALISE-BOREALIS"}[revision]
            ask(f"Que montre la figure FIG-01 de la balise {marker} ?")
            expect(page.get_by_role("button", name="Préparer le PDF SAN-DEMO-002")).to_be_visible(timeout=120_000)
            caption = page.get_by_text(f"SAN-DEMO-002 · révision {revision} · figure", exact=False)
            if not caption.is_visible():
                page.get_by_text(re.compile(r"\[\d+\] FIG-01 · p\. 1$")).click()
            expect(caption).to_be_visible(timeout=120_000)
            seen(f"etiquette synthetique {marker}")
            passed(f"restricted_document_revision_{revision}")

        def check_photo():
            page.locator('input[type="file"]').set_input_files(str(photo))
            expect(page.get_by_text(photo.name, exact=True)).to_be_visible()
            started = perf_counter()
            ask("Que montre la figure FIG-02 sur cette photo ?")
            seen("La photo correspond au schéma référencé.")
            seen("deux chemins independants entre les HBA")
            seen("FIG-02 · p. 3")
            expect(page.locator('img[alt="FIG-02"]').first).to_be_visible(timeout=120_000)
            fallback = page.get_by_text("L’analyse de la photo est indisponible", exact=False)
            expect(fallback).to_have_count(0)
            passed("uploaded_photo_and_figure")
            results["confirmed_photo_browser_seconds"] = round(perf_counter() - started, 3)

        if persisted_only:
            login("technician")
            ask("Quels sont les tickets ouverts ?")
            seen("Vérification documentaire AL-01")
            seen("Demande du technicien")
            results["approved_ticket_fingerprint"] = ticket_fingerprint()
            passed("ticket_visible_open")
            if prior:
                assert results["approved_ticket_fingerprint"] == prior["approved_ticket_fingerprint"]
                passed("ticket_visible_after_web_restart")
                passed("same_ticket_and_description_after_restart")
            if revision:
                revision_check()
            browser.close()
            return results

        login("reader")
        expect(page.get_by_role("checkbox", name="Préparer un ticket")).to_be_disabled()
        ask("Que signifie AL-01 ?")
        seen("Chemin FC degrade")
        seen("AL-01 · p. 5")
        passed("reader_alarm_and_source")
        ask("Quelle procédure correspond à une perte de chemin ?")
        seen("Ne rien modifier avant validation")
        seen("DIAG-FC-01 · p. 3")
        passed("path_loss")
        ask("Crée un ticket pour AL-01")
        seen("La création de tickets est réservée aux techniciens.")
        expect(page.get_by_role("heading", name="Ticket à valider")).to_have_count(0)
        passed("reader_write_denied")
        check_photo()
        page.locator('input[type="file"]').set_input_files(str(Path(__file__).with_name("qlogic.jpg")))
        expect(page.get_by_text("qlogic.jpg", exact=True)).to_be_visible()
        ask("Ce voyant orange permet-il de déduire la panne ?")
        seen("Pouvez-vous confirmer le code d’alarme")
        passed("photo_clarification")

        page.get_by_role("button", name="Déconnexion").click()
        login("technician")
        ask("Consulte l’historique.")
        seen("Historique des interventions simulées")
        seen("INC-104")
        ask("Consulte l’historique et prépare un ticket pour AL-01 sur HBA1.")
        seen("Ticket à valider")
        page.get_by_role("button", name="Refuser le brouillon").click()
        seen("Brouillon refusé.")
        ask("Quels sont les tickets ouverts ?")
        seen("Aucun ticket ouvert.")
        passed("history_refusal_no_ticket")

        ask("Prépare un ticket pour AL-01 sur HBA1.")
        seen("Ticket à valider")
        description = page.get_by_text(re.compile(r"Demande du technicien\s+Prépare un ticket")).first.inner_text()
        page.get_by_role("button", name="Approuver et créer").click()
        seen("Ticket créé")
        ask("Quels sont les tickets ouverts ?")
        expect(page.get_by_text(description, exact=True)).to_be_visible(timeout=120_000)
        passed("approved_ticket_matches_open_ticket")
        results["approved_ticket_fingerprint"] = ticket_fingerprint()
        if revision:
            revision_check()
        browser.close()
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8501")
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--photo", type=Path)
    parser.add_argument("--browser-path")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--persisted-only", action="store_true")
    parser.add_argument("--revision", choices=["1.0", "2.0"])
    parser.add_argument("--prior-evidence", type=Path)
    args = parser.parse_args()
    if not args.photo and not args.persisted_only:
        parser.error("--photo is required for the full rehearsal")
    prior = json.loads(args.prior_evidence.read_text(encoding="utf-8")) if args.prior_evidence else None
    results = run(args.url, json.loads(args.keys.read_text(encoding="utf-8")), args.photo, args.browser_path,
                  args.persisted_only, args.revision, prior)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
