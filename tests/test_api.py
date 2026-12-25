import hashlib
import importlib.util
import json
import os
import runpy
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from maintidoc.corpus import DOCUMENT, ROOT
from maintidoc.maintenance import Maintenance
from maintidoc.retrieval import Index
from test_workflow import TestEncoders


@unittest.skipUnless(importlib.util.find_spec("fastapi"), "install requirements-service.txt")
class ApiTest(unittest.TestCase):
    def test_deadline_reserves_capacity_until_worker_finishes(self):
        from fastapi.testclient import TestClient
        from maintidoc.api import create_api

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            accounts = root / "accounts.json"
            accounts.write_text(json.dumps({"reader": {
                "role": "reader", "sha256": hashlib.sha256(b"fixture-reader").hexdigest()}}), encoding="utf-8")
            index = Index(root, TestEncoders())
            index.index()
            index.client.close()

            def factory():
                reopened = Index(root, TestEncoders())

                def slow_search(*args, **kwargs):
                    time.sleep(.3)
                    return []

                reopened.search = slow_search
                return reopened

            service = create_api(factory, lambda: Maintenance(root), request_seconds=.18)
            with patch.dict(os.environ, {"MAINTIDOC_ACCOUNTS": str(accounts)}), TestClient(service) as client:
                request = {"json": {"question": "Un sujet libre."}, "auth": ("reader", "fixture-reader")}
                self.assertEqual(client.post("/v1/query", **request).status_code, 504)
                self.assertEqual(client.post("/v1/query", **request).status_code, 429)

    def test_authorization_sources_and_exact_idempotent_decision(self):
        from fastapi.testclient import TestClient
        from maintidoc.api import create_api

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            accounts = {
                "reader": {"role": "reader"},
                "technician": {"role": "technician", "documents": [DOCUMENT, "SAN-DEMO-002"]},
                "other": {"role": "technician"},
            }
            for name, record in accounts.items():
                record["sha256"] = hashlib.sha256(f"fixture-{name}".encode()).hexdigest()
            path = root / "accounts.json"
            path.write_text(json.dumps(accounts), encoding="utf-8")
            index = Index(root, TestEncoders())
            index.index()
            create = runpy.run_path(str(ROOT / "evaluation-data/create_fixture.py"))["create"]
            fixture = create(root / "restricted.pdf", "1.0")
            index.index(fixture, document_id="SAN-DEMO-002")
            index.client.close()

            def factory():
                return Index(root, TestEncoders())

            reader = ("reader", "fixture-reader")
            technician = ("technician", "fixture-technician")
            other = ("other", "fixture-other")
            service = create_api(factory, lambda: Maintenance(root))
            with patch.dict(os.environ, {"MAINTIDOC_ACCOUNTS": str(path)}), TestClient(service) as client:
                self.assertEqual(client.get("/health").status_code, 200)
                self.assertEqual(client.post("/v1/query", json={"question": "AL-01"}).status_code, 401)
                result = client.post("/v1/query", json={"question": "AL-01", "prepare_ticket": True}, auth=reader)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["claims"][0]["source"]["element_id"], "AL-01")
                self.assertNotIn("approval_id", result.json())
                self.assertEqual(client.get("/v1/sources/SAN-MAN-001/5/AL-01", auth=reader).status_code, 200)
                restricted = "/v1/sources/SAN-DEMO-002/1/FIG-01?image=true"
                self.assertEqual(client.get(restricted, auth=reader).status_code, 404)
                self.assertEqual(client.get(restricted, auth=technician).status_code, 200)
                pending = client.post("/v1/query", json={"question": "Prépare un ticket AL-01."},
                                      auth=technician)
                self.assertEqual(pending.status_code, 200, pending.text)
                staged = pending.json()
                url = "/v1/approvals/" + staged["approval_id"]
                decision = {"approve": True, "draft": staged["draft"]}
                self.assertEqual(client.post(url, json=decision, auth=other).status_code, 404)
                changed = {"approve": True, "draft": {**staged["draft"], "title": "Contenu changé"}}
                self.assertEqual(client.post(url, json=changed, auth=technician).status_code, 409)
                ticket = client.post(url, json=decision, auth=technician)
                self.assertEqual(ticket.status_code, 200, ticket.text)
                retry = client.post(url, json=decision, auth=technician)
                self.assertEqual(retry.json()["ticket"], ticket.json()["ticket"])

            restarted = create_api(factory, lambda: Maintenance(root), account_quota=1)
            with patch.dict(os.environ, {"MAINTIDOC_ACCOUNTS": str(path)}), TestClient(restarted) as client:
                opened = client.post("/v1/query", json={"question": "Quels sont les tickets ouverts ?"},
                                     auth=technician).json()
                stored = opened["maintenance"]["get_open_tickets"]["tickets"]
                self.assertEqual(len(stored), 1)
                self.assertEqual(stored[0]["description"], staged["draft"]["description"])
                self.assertEqual(client.post("/v1/query", json={"question": "AL-01"}, auth=technician).status_code, 429)
