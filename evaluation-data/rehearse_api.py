"""Exercise the deployed FastAPI app with isolated coursework accounts."""
import argparse
import hashlib
import json
from pathlib import Path

import httpx


def fingerprint(ticket):
    return hashlib.sha256(f"{ticket['ticket_id']}\n{ticket['description']}".encode()).hexdigest()


def run(url, keys, prior=None):
    with httpx.Client(base_url=url, timeout=65) as api:
        reader = ("reader", keys["reader"])
        technician = ("technician", keys["technician"])
        assert api.get("/health").status_code == 200

        def query(question, user=technician, **fields):
            result = api.post("/v1/query", auth=user, json={
                "question": question, "equipment_id": "CLIM-LAB-1000", **fields})
            result.raise_for_status()
            assert result.headers["Cache-Control"] == "private, no-store"
            return result.json()

        def tickets():
            return query("Quels sont les tickets ouverts ?")["maintenance"]["get_open_tickets"]["tickets"]

        if prior is not None:
            stored = tickets()
            assert len(stored) == 1 and fingerprint(stored[0]) == prior["ticket_fingerprint"]
            return {"same_climate_ticket_after_api_restart": True, "ticket_fingerprint": fingerprint(stored[0])}

        assert api.post("/v1/query", json={"question": "AL-01"}).status_code == 401
        assert not query("Que signifie REF-2131 ?", reader)["claims"]
        reference = query("Que signifie REF-2131 ?")["claims"][0]
        assert reference["source"]["document_id"] == "CLIM-DOC-013"
        assert "Capteur Lapis" in reference["statement"]
        path = "/v1/sources/CLIM-DOC-013/1/REF-2131"
        assert api.get(path, auth=reader).status_code == 404
        retrieved = api.get(path, auth=technician)
        assert retrieved.status_code == 200 and retrieved.content.startswith(b"%PDF")
        assert tickets() == []

        def proposed():
            return query("Prépare un ticket pour REF-2131.")

        def approve(draft, decision, **fields):
            return api.post("/v1/approvals/" + draft["approval_id"], auth=technician,
                            json={"approve": decision, "draft": {**draft["draft"], **fields}})

        assert not query("Crée un ticket pour REF-2131.", reader).get("approval_id")
        refused = proposed()
        assert approve(refused, False).status_code == 200
        assert tickets() == []
        draft = proposed()
        assert approve(draft, True, title="Contenu modifié").status_code == 409
        approved = approve(draft, True)
        approved.raise_for_status()
        same = approve(draft, True)
        same.raise_for_status()
        assert same.json()["ticket"] == approved.json()["ticket"]
        stored = tickets()
        assert len(stored) == 1 and stored[0]["description"] == draft["draft"]["description"]
        return {"unauthenticated_denied": True, "second_family_cited_answer": True, "scoped_pdf": True,
                "reader_has_no_draft": True, "refusal_no_write": True, "edited_draft_rejected": True,
                "approved_draft_exact_and_duplicate_stable": True, "ticket_fingerprint": fingerprint(stored[0])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8002")
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prior", type=Path)
    args = parser.parse_args()
    keys = json.loads(args.keys.read_text(encoding="utf-8"))
    prior = json.loads(args.prior.read_text(encoding="utf-8")) if args.prior else None
    result = run(args.url, keys, prior)
    args.output.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
