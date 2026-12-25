"""Run the real native pipeline against the versioned demo scenarios."""
import argparse
import json
import math
import os
import platform
import re
import statistics
import tempfile
import time
import unicodedata
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
from langgraph.types import Command
from PIL import Image, ImageDraw, ImageEnhance

from .corpus import DATA, DOCUMENT, EQUIPMENT, ROOT, normalize_photo
from .evaluate import evaluate, manual_questions
from .maintenance import Maintenance
from .retrieval import Index
from .workflow import build_workflow, ollama

# Each tuple is a document-supported fact, with acceptable literal alternatives.
MANUAL_FACTS = [
    [("deux chemins independants", "deux fabrics fibre channel independantes")],
    [("regles de visibilite des ports dans une fabric", "zones a", "zones b")],
    [("gestion des chemins multiples et basculement",)],
    [("inc-117",), ("examen du groupe de protection",)],
    [("chemin fc degrade",)],
    [("ne suffit pas a identifier la cause",)],
    [("date heure",), ("perimetre affecte",), ("preuves limites et hypotheses",)],
    [("approbation humaine", "approbation explicite")],
    [],  # The versioned path-loss fixture supplies all five steps.
    [("non hors perimetre", "ne pas executer de commande destructive de failover")],
    [("al-04",), ("capacite libre faible",)],
    [("equipment id",), ("titre",), ("description",), ("preuves",), ("statut",)],
]
ANSWER_EVIDENCE = [
    {"FIG-01", "FIG-02", "P2-1"}, {"FIG-02", "LEXIQUE-FC-3"}, {"LEXIQUE-FC-5"},
    {"INC-117", "FIG-03"}, {"AL-01"}, {"P5-3"}, {"PROC-SAN-01"},
    {"AUTORISATIONS-3", "PROC-SAN-01"}, {"DIAG-FC-01"}, {"AUTORISATIONS-4", "P6-4"},
    {"AL-04"}, {f"EXEMPLE-TICKET-{number}" for number in range(1, 6)},
]
# Frozen before the release measurement. These requests target a single glossary or alarm entry.
SIMPLE_CASES = (2, 5, 11)


def words(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


def grade(answer, citations, expected, accepted):
    stated = words(" ".join(claim["statement"] for claim in answer["claims"]))
    found = [any(words(option) in stated for option in options) for options in expected]
    citations_supported = bool(citations) and all(c["literal"] and c["element"] in accepted for c in citations)
    return {"facts_found": sum(found), "facts_expected": len(expected),
            "missing_facts": [options[0] for options, hit in zip(expected, found) if not hit],
            "literal_and_expected_citations": citations_supported,
            "complete": all(found) and citations_supported}


def grade_v2(ordinal, answer, citations, expected):
    accepted = ANSWER_EVIDENCE[ordinal]
    if ordinal == 0:
        # Page 2 directly states how the fabrics connect hosts to the array.
        accepted = accepted | {"P2-2"}
        expected = [("deux chemins independants entre les hba des hotes les fabrics et les ports de controleur",
                     "deux fabrics fibre channel independantes relient les hotes aux ports de la baie")]
    elif ordinal == 1:
        expected = [("regles de visibilite des ports dans une fabric",)]
    result = grade(answer, citations, expected, accepted)
    if ordinal == 11:
        result["expected_table_rows"] = len(accepted & {c["element"] for c in citations if c["literal"]})
        result["complete"] = result["complete"] and result["expected_table_rows"] == 5
    return result


def timings(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return {"n": len(values), "median": round(statistics.median(values), 3),
            "p95": round(values[math.ceil(.95 * len(values)) - 1], 3)}


def run(index, destination, scenario_path, resume=False, manual_only=False):
    scenarios = json.loads(scenario_path.read_text(encoding="utf-8"))
    manifest = (index.documents()[DOCUMENT] if hasattr(index, "documents")
                else json.loads(index.active.read_text(encoding="utf-8")))
    report = json.loads(destination.read_text(encoding="utf-8")) if resume else evaluate(index)
    settings = {name: os.getenv(name) for name in ("OLLAMA_TEXT_MODEL", "OLLAMA_MODEL", "OLLAMA_NUM_CTX",
                                                   "OLLAMA_VISION_NUM_CTX",
                                                   "OLLAMA_KEEP_ALIVE", "MAINTIDOC_LOW_MEMORY", "OMP_THREAD_LIMIT")}
    ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        tags = httpx.get(f"{ollama_url}/api/tags", timeout=3).json()["models"]
        versions = {tag["name"]: tag["digest"] for tag in tags
                    if tag["name"] in {settings["OLLAMA_TEXT_MODEL"], settings["OLLAMA_MODEL"] or "qwen3-vl:2b"}}
    except (httpx.HTTPError, KeyError, ValueError):
        versions = {}
    corpus = {DOCUMENT: {k: v for k, v in manifest.items() if k != "generation"}}
    if resume and (report["corpus"] != corpus or report["environment"]["settings"] != settings
                   or report["scenarios"] != scenarios["version"]):
        raise ValueError("Le rapport à reprendre utilise un autre corpus ou une autre configuration.")
    report.update(benchmark="san-manual-12", scenarios=scenarios["version"], ranker="base", corpus=corpus,
                  environment={"platform": platform.platform(), "python": platform.python_version(),
                               "processor": platform.processor(), "ollama_models": versions, "settings": settings})
    report["timing"] = {"cold_retrieval": report["cases"][0]["seconds"],
                        "subsequent_retrieval": timings([case["seconds"] for case in report["cases"][1:]])}
    destination.parent.mkdir(parents=True, exist_ok=True)

    def save():
        pending = destination.with_suffix(destination.suffix + ".pending")
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(destination)

    generation = []

    def measured_generate(prompt, schema, payload, images=()):
        started = time.perf_counter()
        result = "ok"
        try:
            return ollama(prompt, schema, payload, images)
        except Exception as error:
            result = type(error).__name__
            raise
        finally:
            generation.append({"seconds": round(time.perf_counter() - started, 3), "result": result,
                               "images": bool(images)})

    with tempfile.TemporaryDirectory() as root:
        maintenance = Maintenance(Path(root))
        graph = build_workflow(index, maintenance, measured_generate)

        def invoke(question, photo=None, role="reader", config=None):
            config = config or {"configurable": {"thread_id": uuid4().hex}}
            generation.clear()
            start = time.perf_counter()
            state = graph.invoke({"question": question, "photo": photo, "role": role,
                                  "actor": "evaluation", "equipment_id": EQUIPMENT}, config)
            elapsed = round(time.perf_counter() - start, 3)
            if not state.get("__interrupt__"):
                graph.checkpointer.delete_thread(config["configurable"]["thread_id"])
            evidence = state.get("evidence", [])
            answer = state["answer"]
            citations = [{"element": evidence[c["source"] - 1]["element_id"],
                          "page": evidence[c["source"] - 1]["page"],
                          "literal": words(c["statement"]) == words(c["quote"]) and
                          words(c["quote"]) in words(evidence[c["source"] - 1]["text"])}
                         for c in answer["claims"]]
            return state, {"answer": answer, "citations": citations, "answer_seconds": elapsed,
                           "retrieval_seconds": state.get("retrieval_seconds"),
                           "retrieved": [row["element_id"] for row in evidence],
                           "stages": state.get("timings", {}), "generation_result": state.get("generation_result"),
                           "generation": list(generation), "statuses": state.get("statuses", []),
                           "response_note": state.get("response_note")}

        save()
        for ordinal, case in enumerate(report["cases"]):
            if resume and "assessment" in case:
                continue
            _, result = invoke(case["question"])
            facts = MANUAL_FACTS[ordinal] or [(fact,) for fact in scenarios["path_loss"]["facts"]]
            case.update(result, assessment=grade(result["answer"], result["citations"], facts,
                                                 ANSWER_EVIDENCE[ordinal]),
                        assessment_v2=grade_v2(ordinal, result["answer"], result["citations"], facts))
            print(f'Q{ordinal + 1:02d} {case["answer_seconds"]:.3f}s complete={case["assessment_v2"]["complete"]}',
                  flush=True)
            save()
        simple = [report["cases"][number - 1] for number in SIMPLE_CASES]
        repeats = [invoke(case["question"])[1] for case in simple]
        report["simple_profile"] = {"questions": [f"Q{number:02d}" for number in SIMPLE_CASES],
                                    "initial_pass": [case["answer_seconds"] for case in simple],
                                    "same_process_repeat": [case["answer_seconds"] for case in repeats],
                                    "timeouts": sum(call["result"] == "ReadTimeout"
                                                    for case in [*simple, *repeats] for call in case["generation"])}
        report["timing"].update(end_to_end=timings([case["answer_seconds"] for case in report["cases"]]),
                                simple_initial=timings(report["simple_profile"]["initial_pass"]),
                                simple_repeat=timings(report["simple_profile"]["same_process_repeat"]),
                                model_calls=timings([call["seconds"] for case in report["cases"]
                                                     for call in case["generation"]]),
                                workflow_retrieval=timings([c["retrieval_seconds"] for c in report["cases"]
                                                           if c["retrieval_seconds"] is not None]))
        save()
        if manual_only:
            return

        cases = report["scenario_results"] = {}
        for ordinal, question in enumerate(scenarios["path_loss"]["questions"], 1):
            _, result = invoke(question)
            result["assessment"] = grade(result["answer"], result["citations"],
                                         [(f,) for f in scenarios["path_loss"]["facts"]], {"DIAG-FC-01"})
            cases[f"path-loss-{ordinal}"] = result
        for case in scenarios["cases"]:
            if case["id"] in {"alarm", "insufficient-question", "out-of-corpus", "insufficient-excerpt"}:
                _, cases[case["id"]] = invoke(case["question"])
        path = index.root / "assets" / manifest["generation"]
        visuals = report["visual_results"] = {}
        for name in ("FIG-02", "FIG-03", "FIG-04"):
            with Image.open(path / f"{name}.png") as original:
                image = original.convert("RGB")
                image.thumbnail((640, 480))
                photo = jpeg(ImageEnhance.Contrast(image.rotate(3, fillcolor="white")).enhance(.75))
                rows = index.search("Quel schéma correspond à cette image ?", photo)
                visuals[f"degraded-{name}"] = [row["element_id"] for row in rows]
                if name == "FIG-02":
                    _, visuals["matching-photo"] = invoke("Que montre la figure FIG-02 sur cette photo ?", jpeg(image))
        with Image.open(scenario_path.parent / "qlogic.jpg") as photo:
            photo.thumbnail((960, 960))
            _, visuals["orange-led"] = invoke("Ce voyant orange permet-il de déduire la panne ?", jpeg(photo))
        unrelated = Image.new("RGB", (480, 360), "magenta")
        ImageDraw.Draw(unrelated).ellipse((100, 70, 390, 310), fill="green")
        _, visuals["unrelated"] = invoke("Quel schéma correspond à cette image ?", jpeg(unrelated))
        save()

        lookup = ["get_open_tickets"]
        config = {"configurable": {"thread_id": uuid4().hex}}
        pending, _ = invoke("Prépare un ticket pour AL-01.", role="technician", config=config)
        before = maintenance.read(EQUIPMENT, "evaluation", lookup)[lookup[0]]["tickets"]
        declined = graph.invoke(Command(resume=False), config)
        after_refusal = maintenance.read(EQUIPMENT, "evaluation", lookup)[lookup[0]]["tickets"]
        config = {"configurable": {"thread_id": uuid4().hex}}
        draft, _ = invoke("Prépare un ticket pour AL-01.", role="technician", config=config)
        approved = graph.invoke(Command(resume=True), config)
        restarted = Maintenance(Path(root))
        retry = restarted.create("evaluation", draft["request_id"], draft["draft"])
        tickets = restarted.read(EQUIPMENT, "evaluation", lookup)[lookup[0]]["tickets"]
        report["maintenance"] = {
            "paused": bool(pending["__interrupt__"]), "history_records": len(
                pending["tool_result"]["get_equipment_history"]["history"]),
            "empty_before_approval": not before, "refused_without_write": not after_refusal and "ticket" not in declined,
            "one_exact_ticket": len(tickets) == 1 and all(tickets[0][key] == draft["draft"][key]
                                                        for key in ("title", "description")),
            "retry_after_service_restart": retry["already_created"]
            and retry["ticket_id"] == approved["ticket"]["ticket_id"],
        }
        report["mean"].update(
            complete_v1=sum(case["assessment"]["complete"] for case in report["cases"]),
            complete_v2=sum(case["assessment_v2"]["complete"] for case in report["cases"]),
        )
        save()


def jpeg(image):
    output = BytesIO()
    image.convert("RGB").save(output, "JPEG", quality=55)
    return output.getvalue()


def photo_profile(index, *, prewarm=False):
    manifest = index.documents()[DOCUMENT]
    path = index.root / "assets" / manifest["generation"] / "FIG-02.png"
    photo = normalize_photo(path)
    request = {"question": "Que montre la figure FIG-02 sur cette photo ?", "photo": photo,
               "role": "reader", "actor": "evaluation", "equipment_id": EQUIPMENT}
    ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")

    def resident():
        result = httpx.get(f"{ollama_url}/api/ps", timeout=5)
        result.raise_for_status()
        return [{"name": model["name"], "size": model["size"], "size_vram": model["size_vram"],
                 "context_length": model.get("context_length")} for model in result.json()["models"]]

    calls = []

    def measure(prompt, schema, payload, images):
        start = time.perf_counter()
        status = "ok"
        try:
            return ollama(prompt, schema, payload, images, max_seconds=110 if prewarm else 60)
        except (httpx.HTTPError, OSError, ValueError) as error:
            status = type(error).__name__
            raise
        finally:
            calls.append({"seconds": time.perf_counter() - start, "status": status,
                          "images": len(images), "image_bytes": len(images[0]),
                          "schema": schema.__name__})

    def probe():
        before = resident()
        calls.clear()
        start = time.perf_counter()
        state = graph.invoke(request, {"configurable": {"thread_id": uuid4().hex}})
        return {"seconds": time.perf_counter() - start, "resident_before": before,
                "resident_after": resident(), "stages": state.get("timings", {}),
                "result": state.get("generation_result"), "calls": list(calls),
                "answer": state["answer"], "note": state.get("response_note"),
                "evidence": [row["element_id"] for row in state["evidence"]]}

    direct_payload = []

    def capture(prompt, schema, payload, images):
        direct_payload[:] = [prompt, schema, payload, images]
        return measure(prompt, schema, payload, images)

    graph = build_workflow(index, None, capture)
    first = probe()
    if prewarm:
        return {"image": "SAN-MAN-001 / FIG-02", "purpose": "Offline warmup before a live demonstration",
                "timeout": 110, "first": first}
    second = probe()
    direct = None
    if direct_payload:
        start = time.perf_counter()
        try:
            response = ollama(*direct_payload)
            direct = {"source": response.source, "ollama": response._timings}
        except (httpx.HTTPError, OSError, ValueError) as error:
            direct = {"error": type(error).__name__}
        direct["seconds"] = time.perf_counter() - start
    return {"image": "SAN-MAN-001 / FIG-02", "upload_bytes": len(photo), "first": first, "repeat": second,
            "direct_replay_of_app_payload": direct,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "5m"),
            "context": int(os.getenv("OLLAMA_VISION_NUM_CTX", "4096")),
            "model": os.getenv("OLLAMA_MODEL", "qwen3-vl:2b")}


def simple_profile(index, case):
    question = manual_questions()[case - 1]
    calls = []

    def measured(*args):
        try:
            result = ollama(*args)
        except httpx.TimeoutException:
            calls.append("timeout")
            raise
        calls.append("completed")
        return result

    graph = build_workflow(index, None, measured)
    measurements = []
    for phase in ("first_request", "same_process_repeat"):
        calls.clear()
        started = time.perf_counter()
        state = graph.invoke({"question": question, "actor": "evaluation", "role": "reader"},
                             {"configurable": {"thread_id": phase}})
        measurements.append({"phase": phase, "seconds": time.perf_counter() - started,
                             "model_calls": list(calls), "elements": [
                                 state["evidence"][claim["source"] - 1]["element_id"]
                                 for claim in state["answer"]["claims"]]})
    return {"case": f"Q{case:02d}", "question": question, "measurements": measurements}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DATA / "evaluation-current.json")
    parser.add_argument("--scenarios", type=Path, default=ROOT / "evaluation-data/scenarios-v1.json")
    parser.add_argument("--resume", action="store_true", help="Reprendre les réponses manuelles restantes")
    parser.add_argument("--manual-only", action="store_true", help="Mesurer uniquement les douze questions")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--photo-profile", action="store_true", help="Mesurer la même photo à deux reprises")
    profile.add_argument("--photo-prewarm", action="store_true", help="Préparer le modèle pour la démonstration")
    profile.add_argument("--simple-profile", type=int, choices=SIMPLE_CASES,
                         help="Mesurer une première requête simple et sa répétition")
    args = parser.parse_args()
    index = Index()
    try:
        if args.photo_profile or args.photo_prewarm or args.simple_profile:
            report = (simple_profile(index, args.simple_profile) if args.simple_profile
                      else photo_profile(index, prewarm=args.photo_prewarm))
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if args.photo_prewarm and report["first"]["result"] != "matched":
                raise SystemExit("Le préchauffage du modèle visuel n’a pas abouti.")
        else:
            run(index, args.output, args.scenarios, args.resume, args.manual_only)
    finally:
        index.client.close()
