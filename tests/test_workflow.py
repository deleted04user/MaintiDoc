import asyncio
import json
import math
import os
import runpy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from zlib import crc32

from langgraph.types import Command
from qdrant_client.http.exceptions import ApiException

from maintidoc.corpus import DOCUMENT, EQUIPMENT, MANUAL, ROOT
from maintidoc.maintenance import Maintenance, connect
from maintidoc.retrieval import Index, lexical
from maintidoc.telegram import reply
from maintidoc.workflow import ANSWER_PROMPT, Answer, Claim, build_workflow, ollama

SCENARIOS = json.loads((ROOT / "evaluation-data/scenarios-v1.json").read_text(encoding="utf-8"))

class TestEncoders:
    signature = "test-only"

    def texts(self, values):
        return [[1.0, 0.0] for _ in values]

    def images(self, values):
        angles = [crc32(value if isinstance(value, bytes) else value.read_bytes()) / 2**32 * math.tau
                  for value in values]
        return [[math.cos(angle), math.sin(angle)] for angle in angles]

    def rank(self, query, values):
        words = set(lexical(query).indices)
        return [len(words.intersection(lexical(value).indices)) for value in values]


class MaintiDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.storage.cleanup)
        cls.root = Path(cls.storage.name)
        index = Index(cls.root, TestEncoders())
        try:
            cls.manifest = index.index(MANUAL)
            assert index.index(MANUAL) == cls.manifest
        finally:
            index.client.close()
        cls.index = Index(cls.root, TestEncoders())
        cls.addClassCleanup(cls.index.client.close)
        cls.maintenance = Maintenance(cls.root)

    def test_retrieves_persisted_alarm_and_figure(self):
        alarm = self.index.search("Que signifie AL-01 ?")[0]
        self.assertEqual((alarm["element_id"], alarm["page"], alarm["revision"]), ("AL-01", 5, "1.1"))
        self.assertIn("Chemin FC degrade", alarm["table"].values())
        photo = (self.root / "assets" / self.manifest["generation"] / "FIG-02.png").read_bytes()
        figure = self.index.search("Schéma FIG-02", photo)[0]
        self.assertEqual((figure["element_id"], figure["page"]), ("FIG-02", 3))
        self.assertIn("OCR:", figure["text"])

    def test_retries_invalid_citation(self):
        calls = []

        def generate(prompt, schema, payload, images=()):
            calls.append(payload)
            row = next(row for row in payload["sources"] if row["element"] == "LEXIQUE-FC-5")
            quote = "Citation inventée pour le test." if len(calls) == 1 else row["text"]
            return Answer(claims=[Claim(source=row["source"], statement=quote, quote=quote)])

        graph = build_workflow(self.index, self.maintenance, generate)
        result = graph.invoke(self.state("MPIO ?"), self.config("citations"))
        self.assertEqual(len(calls), 2)
        self.assertIn("Gestion des chemins multiples", result["answer"]["claims"][0]["quote"])

    def test_unsourced_model_clarification_cannot_override_alarm_reference(self):
        def generate(prompt, schema, payload, images=()):
            return Answer(clarification="Le voyant impose un remplacement immédiat.")

        graph = build_workflow(self.index, self.maintenance, generate)
        result = graph.invoke(self.state("Que signifie AL-01 ?"), self.config("fallback"))
        self.assertEqual(result["answer"]["clarification"], "")
        self.assertIn("Chemin FC degrade", result["answer"]["claims"][0]["quote"])

    def test_mcp_requires_approval_and_creates_exact_draft_once(self):
        # Extractive model stand-in. The MCP transport and ticket store are real.
        def generate(prompt, schema, payload, images=()):
            quote = "Chemin FC degrade"
            return Answer(claims=[Claim(source=1, statement=quote, quote=quote)])

        graph = build_workflow(self.index, self.maintenance, generate)
        state = self.state("Consulte l’historique et prépare un ticket pour AL-01.")
        result = graph.invoke(state, self.config("refused"))
        self.assertTrue(result["__interrupt__"])
        tools = result["tool_result"]
        self.assertEqual(len(tools["get_equipment_history"]["history"]), 4)
        self.assertEqual(tools["get_open_tickets"]["tickets"], [])
        denied = graph.invoke(Command(resume=False), self.config("refused"))
        self.assertNotIn("ticket", denied)
        pending = graph.invoke(state, self.config("approved"))
        draft = pending["draft"]
        with self.assertRaises(ExceptionGroup):
            asyncio.run(self.maintenance._call("technician", [
                ("create_ticket", {**draft, "approval_token": "invalid"}),
            ]))
        approved = graph.invoke(Command(resume=True), self.config("approved"))
        self.assertEqual(approved["ticket"]["ticket_id"], pending["request_id"])
        retry = self.maintenance.create("technician", pending["request_id"], draft)
        self.assertTrue(retry["already_created"])
        data = self.maintenance.read(EQUIPMENT, "technician", ["get_open_tickets"])
        tickets = data["get_open_tickets"]["tickets"]
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0]["description"], draft["description"])

    def test_orange_light_prompts_for_clarification(self):
        def unused_model(*args, **kwargs):
            self.fail("The model should never be called for this ambiguous alert.")

        graph = build_workflow(self.index, self.maintenance, unused_model)
        result = graph.invoke(self.state("Quelle est la cause du voyant orange ?"), self.config("orange"))
        self.assertIn("code d’alarme", result["answer"]["clarification"])

    def test_path_loss_has_all_five_steps_in_manual_and_paraphrase(self):
        scenario = SCENARIOS["path_loss"]
        graph = build_workflow(self.index, self.maintenance, lambda *args: Answer())
        for number, question in enumerate(scenario["questions"]):
            with self.subTest(question=question):
                result = graph.invoke(self.state(question), self.config(f"path-{number}"))
                claim, = result["answer"]["claims"]
                source = result["evidence"][claim["source"] - 1]
                self.assertEqual((source["element_id"], source["page"]), (scenario["element"], scenario["page"]))
                for fact in scenario["facts"]:
                    self.assertIn(fact, claim["quote"])
                self.assertIn("Controle non intrusif - perte de chemin", claim["quote"])

    def test_insufficient_question_and_out_of_corpus(self):
        graph = build_workflow(self.index, self.maintenance, lambda *args: Answer())
        for case in SCENARIOS["cases"]:
            if case["id"] in {"insufficient-question", "out-of-corpus"}:
                result = graph.invoke(self.state(case["question"]), self.config(case["id"]))
                self.assertTrue(result["answer"]["clarification"])
                self.assertEqual(result["answer"]["claims"], [])

    def test_valid_source_id_with_unrelated_quote_is_rejected(self):
        def generate(prompt, schema, payload, images=()):
            row = next(row for row in payload["sources"] if "MPIO" not in row["text"].upper())
            quote = row["text"][:80]
            return Answer(claims=[Claim(source=row["source"], statement=quote, quote=quote)])

        graph = build_workflow(self.index, self.maintenance, generate)
        result = graph.invoke(self.state("MPIO ?"), self.config("irrelevant"))
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["answer"]["claims"], [])
        self.assertTrue(result["answer"]["clarification"])

    def test_structured_lookups_keep_complete_and_scoped_evidence(self):
        def unused_model(*args, **kwargs):
            self.fail("This documentary lookup should use the scoped source directly.")

        graph = build_workflow(self.index, self.maintenance, unused_model)
        examples = [
            ("Quels contrôles effectuer avant de préparer un ticket ?", ["PROC-SAN-01"],
             ["date/heure", "perimetre affecte", "preuves, limites et hypotheses"]),
            ("Que faut-il vérifier avant un ticket ?", ["PROC-SAN-01"],
             ["date/heure", "perimetre affecte", "preuves, limites et hypotheses"]),
            ("Quel code signale une faible capacité libre ?", ["AL-04"],
             ["Capacite libre faible", "Consulter tendances et politique capacite"]),
            ("De quels champs se compose l’exemple de ticket ?", [
                f"EXEMPLE-TICKET-{n}" for n in range(1, 6)],
             ["Equipment ID", "Titre", "Description", "Preuves", "Statut"]),
            ("À quel niveau se situe le zoning ?", ["LEXIQUE-FC-3", "FIG-02"],
             ["Regles de visibilite des ports dans une fabric", "Switch FC"]),
        ]
        for number, (question, elements, facts) in enumerate(examples):
            with self.subTest(question=question):
                result = graph.invoke(self.state(question), self.config(f"structured-{number}"))
                claims = result["answer"]["claims"]
                self.assertEqual([result["evidence"][c["source"] - 1]["element_id"] for c in claims], elements)
                for fact in facts:
                    self.assertIn(fact, " ".join(c["statement"] for c in claims))
                self.assertNotIn("draft", result)

    def test_ocr_model_and_mcp_failures(self):
        def unavailable(*args):
            raise RuntimeError("unavailable")

        graph = build_workflow(self.index, self.maintenance, unavailable)
        photo = self.index.image_path(self.index.search("FIG-02")[0]).read_bytes()
        with patch("maintidoc.workflow.read_photo_ocr", side_effect=FileNotFoundError):
            result = graph.invoke({**self.state("Quel schéma ?"), "photo": photo}, self.config("ocr"))
        self.assertTrue(result["answer"]["clarification"])
        self.assertTrue(any("lecture" in status for status in result["statuses"]))
        result = graph.invoke(self.state("Pouvez-vous expliquer le réglage MPIO ?"), self.config("model-offline"))
        self.assertEqual(result["attempts"], 1)
        self.assertTrue(result["answer"]["claims"] or result["answer"]["clarification"])
        with patch.object(self.maintenance, "read", side_effect=TimeoutError):
            result = graph.invoke(self.state("Quels tickets sont ouverts ?"), self.config("mcp-offline"))
        self.assertTrue(result["tool_error"])
        self.assertNotIn("draft", result)
        with patch.object(self.index, "rows", side_effect=ApiException("unavailable")):
            result = graph.invoke(self.state("AL-01"), self.config("qdrant-offline"))
        self.assertTrue(any("Qdrant" in status for status in result["statuses"]))
        self.assertFalse(result["answer"]["claims"])

    def test_uploaded_photo_uses_vision_context_and_one_image(self):
        graph = build_workflow(self.index, self.maintenance)
        photo = self.index.image_path(self.index.search("FIG-02")[0]).read_bytes()
        with patch.dict(os.environ, {"OLLAMA_NUM_CTX": "2048", "OLLAMA_VISION_NUM_CTX": "4096"}), patch(
                "maintidoc.workflow.httpx.post") as post:
            post.return_value.json.side_effect = [{"message": {"content": '{"claims": []}'}},
                                                 {"message": {"content": '{"source": 1}'}}]
            ollama(ANSWER_PROMPT, Answer, {"question": "MPIO"})
            self.assertEqual(post.call_args.kwargs["json"]["options"]["num_ctx"], 2048)
            result = graph.invoke({**self.state("Que montre la figure FIG-02 ?"), "photo": photo},
                                  self.config("photo-context"))
            call = post.call_args.kwargs["json"]
            self.assertEqual(call["options"]["num_ctx"], 4096)
            self.assertEqual(len(call["messages"][-1]["images"]), 1)
            reference = json.loads(call["messages"][-1]["content"])
            self.assertIn("FIG-02", reference["description"])
            self.assertEqual(result["generation_result"], "matched")
            self.assertEqual(post.call_count, 2)
            self.assertIn("FIG-02", result["answer"]["claims"][0]["quote"])
        with patch("maintidoc.workflow.httpx.post", side_effect=RuntimeError("unavailable")):
            result = graph.invoke({**self.state("Que montre la figure FIG-02 ?"), "photo": photo},
                                  self.config("photo-offline"))
        self.assertIn("légende du manuel", result["response_note"])
        self.assertIn("FIG-02", result["answer"]["claims"][0]["quote"])
        wrong_photo = self.index.image_path(self.index.search("FIG-03")[0]).read_bytes()
        result = graph.invoke({**self.state("Que montre la figure FIG-02 ?"), "photo": wrong_photo},
                              self.config("photo-wrong"))
        self.assertTrue(result["answer"]["clarification"])
        self.assertEqual(result["answer"]["claims"], [])

    def test_telegram_private_allowlist_and_reader_gate(self):
        graph = build_workflow(self.index, self.maintenance, lambda *args: Answer())
        update = {"message": {"chat": {"type": "private", "id": 42}, "text": "Crée un ticket pour AL-01"}}
        self.assertIsNone(reply(update, {"43"}, graph))
        denied = reply(update, {"42"}, graph)
        self.assertIn("réservée aux techniciens", denied["text"])
        self.assertIn("SAN-MAN-001 révision 1.1, p. 5, AL-01", denied["text"])
        update["message"]["chat"]["type"] = "group"
        self.assertIsNone(reply(update, {"42"}, graph))
        update["message"]["chat"]["type"] = "private"
        update["message"]["text"] = "Quels tickets sont ouverts ?"
        with patch.object(self.maintenance, "read", side_effect=TimeoutError):
            self.assertIn("service de maintenance MCP est indisponible", reply(update, {"42"}, graph)["text"])

    def test_document_permissions_revision_removal_and_failed_upsert(self):
        create = runpy.run_path(str(ROOT / "evaluation-data/create_fixture.py"))["create"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            index = Index(root, TestEncoders())
            try:
                doc = "SAN-DEMO-002"
                first = create(root / "first.pdf", "1.0")
                second = create(root / "second.pdf", "2.0")
                initial = index.index(first, document_id=doc, revision="1.0")
                self.assertEqual(index.index(first, document_id=doc), initial)
                self.assertEqual(index.search("BALISE-AURORE"), [])
                query = "FIG-01 BALISE-AURORE"
                figure = index.search(query, documents={doc})[0]
                self.assertEqual(figure["document_id"], doc)
                self.assertTrue(index.image_path(figure, {doc}).exists())
                with self.assertRaises(PermissionError):
                    index.image_path(figure, {DOCUMENT})
                with self.assertRaises(PermissionError):
                    index.source_path(figure, {DOCUMENT})
                accounts = root / "accounts.json"
                accounts.write_text(json.dumps({"allowed": {"role": "reader", "documents": [doc]},
                                                "limited": {"role": "reader"}}))
                seen = []
                def generate(prompt, schema, payload, images=()):
                    seen.extend(payload["sources"])
                    return Answer()
                graph = build_workflow(index, Maintenance(root), generate)
                with patch.dict(os.environ, {"MAINTIDOC_ACCOUNTS": str(accounts)}):
                    denied = graph.invoke({**self.state(query), "actor": "limited/session"}, self.config("limited"))
                    self.assertEqual(denied["evidence"], [])
                    self.assertEqual(seen, [])
                    permitted = graph.invoke({**self.state(query), "actor": "allowed/session"},
                                             self.config("allowed"))
                    self.assertTrue(permitted["evidence"])
                    self.assertTrue(any("badge violet" in row["text"] for row in seen))
                    self.assertEqual(permitted["tools"], [])
                    self.assertNotIn("draft", permitted)
                # Fail the second collection after the new text vectors were written.
                upsert = index.client.upsert
                def fail_figures(collection, *args, **kwargs):
                    if collection == "maintidoc_figures":
                        raise RuntimeError("simulated upsert failure")
                    return upsert(collection, *args, **kwargs)
                with patch.object(index.client, "upsert", side_effect=fail_figures):
                    with self.assertRaises(RuntimeError):
                        index.index(second, document_id=doc)
                self.assertEqual(index.documents()[doc], initial)
                with self.assertRaises(ValueError):
                    index.index(second, document_id=doc, revision="3.0")
                self.assertEqual(index.documents()[doc], initial)
                index.index(second, document_id=doc, revision="2.0")
                self.assertFalse(index.current([figure], {doc}))
                self.assertTrue(all(row["revision"] == "2.0" for row in index.search(query, documents={doc})))
            finally:
                index.client.close()
            index = Index(root, TestEncoders())
            try:
                self.assertEqual(index.documents()[doc]["revision"], "2.0")
                self.assertTrue(index.remove(doc))
                self.assertEqual(index.search(query, documents={doc}), [])
            finally:
                index.client.close()

    def test_approval_binding_concurrent_retries_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = {"equipment_id": EQUIPMENT, "title": "Vérification", "description": "Contrôle fictif"}
            maintenance = Maintenance(root)
            actor = "technician/session"
            request = "1" * 32
            pending = "2" * 32
            maintenance.stage(actor, request, draft)
            maintenance.stage(actor, pending, draft)
            with self.assertRaises(PermissionError):
                maintenance.decide("other/session", request, draft, True)
            with self.assertRaises(PermissionError):
                maintenance.decide(actor, request, {**draft, "title": "Modifié"}, True)
            with self.assertRaises(PermissionError):
                Maintenance(root).decide(actor, pending, draft, True)
            with self.assertRaises(ExceptionGroup):
                maintenance.create(actor, request, draft)
            maintenance.decide(actor, request, draft, True)
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: maintenance.create(actor, request, draft), range(2)))
            self.assertEqual({item["ticket_id"] for item in results}, {request})
            self.assertEqual(sorted(item["already_created"] for item in results), [False, True])
            restarted = Maintenance(root)
            self.assertTrue(restarted.create(actor, request, draft)["already_created"])
            opened = restarted.read(EQUIPMENT, actor, ["get_open_tickets"])["get_open_tickets"]["tickets"]
            self.assertEqual([(row["title"], row["description"]) for row in opened],
                             [(draft["title"], draft["description"])])
            with closing(connect(root)) as db:
                events = db.execute("SELECT outcome FROM write_audit WHERE request_id=? ORDER BY rowid",
                                    (request,)).fetchall()
                self.assertEqual([row["outcome"] for row in events],
                                 ["staged", "approved", "created", "replayed", "replayed"])

    def test_tickets_with_restricted_sources_are_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            doc = "SAN-DEMO-002"
            accounts = root / "accounts.json"
            accounts.write_text(json.dumps({
                "tech": {"role": "technician", "documents": [DOCUMENT, doc]},
                "reader": {"role": "reader"},
                "authorized": {"role": "reader", "documents": [DOCUMENT, doc]},
            }))
            service = Maintenance(root)
            actor = "tech/session"
            draft = {"equipment_id": EQUIPMENT, "title": "Contrôle fictif", "description": "BALISE-AURORE"}
            with patch.dict(os.environ, {"MAINTIDOC_ACCOUNTS": str(accounts)}):
                service.stage(actor, "3"*32, draft, documents={doc})
                service.decide(actor, "3"*32, draft, True)
                service.create(actor, "3"*32, draft)
                for name, expected in (("reader", 0), ("authorized", 1)):
                    records = service.read(EQUIPMENT, name, ["get_open_tickets"])
                    self.assertEqual(len(records["get_open_tickets"]["tickets"]), expected)

    @unittest.skipUnless(os.getenv("MAINTIDOC_TEST_QDRANT_URL"), "isolated Qdrant server required")
    def test_shared_qdrant_concurrent_writers_and_scoped_reader(self):
        create = runpy.run_path(str(ROOT / "evaluation-data/create_fixture.py"))["create"]
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"QDRANT_URL": os.environ["MAINTIDOC_TEST_QDRANT_URL"]}
        ):
            root = Path(directory)
            doc = "SAN-DEMO-002"
            first = create(root / "first.pdf", "1.0")
            second = create(root / "second.pdf", "2.0")
            clients = [Index(root / "shared", TestEncoders()) for _ in range(3)]
            isolated = Index(root / "isolated", TestEncoders())
            try:
                initial = clients[0].index(first, document_id=doc)
                with ThreadPoolExecutor(max_workers=3) as executor:
                    writes = [executor.submit(client.index, second, document_id=doc) for client in clients[:2]]
                    read = executor.submit(clients[2].search, "FIG-01 BALISE-AURORE", documents={doc})
                    self.assertEqual(writes[0].result(), writes[1].result())
                    during = read.result()
                self.assertTrue(during)
                self.assertEqual(len({row["revision"] for row in during}), 1)
                latest = clients[2].search("FIG-01 BALISE-BOREALIS", documents={doc})
                self.assertTrue(latest)
                self.assertTrue(all(row["revision"] == "2.0" and row["generation"] != initial["generation"]
                                    for row in latest))
                self.assertEqual(clients[2].search("FIG-01 BALISE-BOREALIS"), [])
                self.assertEqual(isolated.search("FIG-01 BALISE-BOREALIS", documents={doc}), [])
            finally:
                for client in [*clients, isolated]:
                    client.client.close()

    @staticmethod
    def state(question):
        return {"question": question, "actor": "technician", "equipment_id": EQUIPMENT}

    @staticmethod
    def config(thread):
        return {"configurable": {"thread_id": thread}, "recursion_limit": 14}
