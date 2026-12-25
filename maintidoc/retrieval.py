import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from functools import cached_property
from io import BytesIO
from pathlib import Path
from time import perf_counter
from uuid import NAMESPACE_URL, uuid4, uuid5
from zlib import crc32

from filelock import FileLock
from qdrant_client import QdrantClient, models as qm
from qdrant_client.http.exceptions import ApiException

from .corpus import DATA, DOCUMENT, EQUIPMENT, EXTRACTION_VERSION, MANUAL, extract
from .publications import Publications

TEXT = "maintidoc_text"
FIGURES = "maintidoc_figures"
EXACT = re.compile(r"\b(?:(?:FIG|AL|INC|DIAG-FC|DISC|PROC-SAN|ALARM-TAB)-\d+|REF-\d{4})\b", re.I)
STOP_WORDS = set("de des du le la les un une et en est sur pour au aux que quel quelle dans".split())
QUESTION_WORDS = ("a ce cette comment correspond faire je l d faut qui quels quelles quoi procedure "
                  "peut pouvez signifie sont quel quelle verification verifier")


class Encoders:
    signature = "minilm-multilingual/clip-b32/bge-m3-int8"

    @cached_property
    def text_model(self):
        from fastembed import TextEmbedding
        return TextEmbedding("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", threads=2)

    @cached_property
    def image_model(self):
        from fastembed import ImageEmbedding
        return ImageEmbedding("Qdrant/clip-ViT-B-32-vision", threads=2)

    @cached_property
    def reranker(self):
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        return TextCrossEncoder("BAAI/bge-reranker-v2-m3-int8", threads=2)

    def texts(self, values):
        return [item.tolist() for item in self.text_model.embed(values, batch_size=8)]

    def images(self, values):
        from PIL import Image
        values = [Image.open(BytesIO(value)).convert("RGB") if isinstance(value, bytes)
                  else value for value in values]
        return [item.tolist() for item in self.image_model.embed(values, batch_size=2)]

    def rank(self, query, values):
        return list(self.reranker.rerank(query, values, batch_size=4))


def plain_text(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower())
                   if not unicodedata.combining(c))


def lexical(text):
    plain = plain_text(text)
    tokens = Counter(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", plain))
    weights = {crc32(word.encode()): count / (count + 0.5)
               for word, count in tokens.items() if word not in STOP_WORDS}
    return qm.SparseVector(indices=list(weights), values=list(weights.values()))


def topic(text):
    return set(lexical(text).indices).difference(lexical(QUESTION_WORDS).indices)


class Index:
    supports_visual_confirmation = True

    def __init__(self, root=DATA, encoders=None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.active = root / "active-index.json"
        self.registry_lock = FileLock(root / "index-writer.lock", timeout=1800)
        self.publications = Publications.configured()
        self.encoders = encoders or Encoders()
        url = os.getenv("QDRANT_URL")
        self.client = (QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY"), timeout=15)
                       if url else QdrantClient(path=str(root / "qdrant"),
                                                force_disable_check_same_thread=True))

    def documents(self):
        if self.publications:
            return self.publications.documents()
        if not self.active.exists():
            return {}
        manifest = json.loads(self.active.read_text(encoding="utf-8"))
        return manifest.get("documents") if "documents" in manifest else {DOCUMENT: manifest}

    def _publish(self, documents):
        if self.publications:
            self.publications.publish(documents)
            return
        pending = self.root / f"{uuid4().hex}.json"
        pending.write_text(json.dumps({"schema": 2, "documents": documents}), encoding="utf-8")
        pending.replace(self.active)

    def index(self, pdf=MANUAL, *, document_id=DOCUMENT, revision=None):
        if not re.fullmatch(r"[A-Z][A-Z0-9-]{1,63}", document_id):
            raise ValueError("Identifiant documentaire invalide.")
        with self.publications.writer() if self.publications else self.registry_lock:
            return self._index(pdf, document_id, revision)

    def _index(self, pdf, document_id, revision):
        content = pdf.read_bytes()
        fingerprint = hashlib.sha256(content).hexdigest()
        documents = self.documents()
        previous = documents.get(document_id, {})
        if (previous.get("sha256") == fingerprint and previous.get("encoder") == self.encoders.signature
                and previous.get("extraction") == EXTRACTION_VERSION
                and (revision is None or revision == previous.get("revision"))
                and self._complete(previous)):
            return previous
        generation = uuid4().hex
        assets = self.root / "assets" / generation
        assets.mkdir(parents=True)
        snapshot = assets / "source.pdf"
        snapshot.write_bytes(content)
        rows = extract(snapshot, assets, document_id=document_id, revision=revision)
        if not rows:
            raise ValueError("Aucune preuve documentaire exploitable.")
        for collection, figures in ((TEXT, False), (FIGURES, True)):
            items = [row for row in rows if (row["kind"] == "figure") == figures]
            if not items:
                continue
            dense = self.encoders.texts([f'{row["heading"]} {row["text"]}' for row in items])
            config = {"semantic": qm.VectorParams(size=len(dense[0]), distance=qm.Distance.COSINE)}
            visual = self.encoders.images([assets / row["image"] for row in items]) if figures else []
            if figures:
                config["visual"] = qm.VectorParams(size=len(visual[0]), distance=qm.Distance.COSINE)
            if not self.client.collection_exists(collection):
                try:
                    self.client.create_collection(
                        collection, vectors_config=config,
                        sparse_vectors_config={"lexical": qm.SparseVectorParams(modifier=qm.Modifier.IDF)},
                    )
                except ApiException:
                    if not self.client.collection_exists(collection):
                        raise
            points = []
            for i, row in enumerate(items):
                vector = {"semantic": dense[i], "lexical": lexical(f'{row["element_id"]} {row["text"]}')}
                if figures:
                    vector["visual"] = visual[i]
                key = uuid5(NAMESPACE_URL, f'{generation}/{row["page"]}/{row["element_id"]}')
                points.append(qm.PointStruct(id=str(key), vector=vector, payload={
                    **row, "filename": pdf.name, "generation": generation, "sha256": fingerprint,
                }))
            self.client.upsert(collection, points=points, wait=True)
        result = {"generation": generation, "sha256": fingerprint, "revision": rows[0]["revision"],
                  "filename": pdf.name, "extraction": EXTRACTION_VERSION,
                  "encoder": self.encoders.signature, "elements": len(rows),
                  "equipment_id": rows[0]["equipment_id"],
                  "figures": sum(row["kind"] == "figure" for row in rows)}
        if self.publications:
            result["asset_checksums"] = self.publications.upload(assets)
        documents[document_id] = result
        self._publish(documents)
        return result

    def _complete(self, manifest):
        snapshot = self.root / "assets" / manifest["generation"] / "source.pdf"
        if self.publications:
            try:
                snapshot = self.publications.materialize(snapshot, manifest["asset_checksums"]["source.pdf"])
            except (KeyError, OSError, ValueError):
                return False
        if not snapshot.is_file() or hashlib.sha256(snapshot.read_bytes()).hexdigest() != manifest["sha256"]:
            return False
        scope = qm.Filter(must=[qm.FieldCondition(
            key="generation", match=qm.MatchValue(value=manifest["generation"]))])
        counts = {TEXT: manifest["elements"] - manifest["figures"], FIGURES: manifest["figures"]}
        return all(not expected or (self.client.collection_exists(collection)
                                    and self.client.count(collection, count_filter=scope).count == expected)
                   for collection, expected in counts.items())

    def remove(self, document_id):
        with self.publications.writer() if self.publications else self.registry_lock:
            documents = self.documents()
            if document_id not in documents:
                return False
            del documents[document_id]
            self._publish(documents)
            return True

    def equipment_scope(self, documents, equipment):
        return frozenset(doc_id for doc_id, entry in self.documents().items()
                         if doc_id in documents and entry.get("equipment_id", EQUIPMENT) == equipment)

    def scope(self, documents):
        registry = self.documents()
        allowed = [manifest for doc, manifest in sorted(registry.items()) if doc in documents]
        if not allowed:
            return None
        if any(entry["encoder"] != self.encoders.signature or entry.get("extraction") != EXTRACTION_VERSION
               for entry in allowed):
            raise ValueError("Index incompatible. Exécutez python -m maintidoc.retrieval.")
        return qm.Filter(must=[qm.FieldCondition(
            key="generation", match=qm.MatchAny(any=[entry["generation"] for entry in allowed]))])

    def rows(self, documents, *, collection=TEXT, **fields):
        scope = self.scope(documents)
        if scope is None or not self.client.collection_exists(collection):
            return []
        scope.must.extend(qm.FieldCondition(key=key, match=qm.MatchValue(value=value))
                          for key, value in fields.items())
        result = []
        offset = None
        while True:
            hits, offset = self.client.scroll(collection, scroll_filter=scope, limit=64, offset=offset)
            result.extend(hit.payload for hit in hits)
            if offset is None:
                return result

    def match_figure(self, photo, documents, timings, labels=""):
        scope = self.scope(documents)
        if scope is None or not self.client.collection_exists(FIGURES):
            return []
        started = perf_counter()
        try:
            visual = self.encoders.images([photo])[0]
            timings["clip_seconds"] = perf_counter() - started
            started = perf_counter()
            hits = self.client.query_points(FIGURES, query=visual, using="visual",
                                            query_filter=scope, limit=1).points
            references = {f"FIG-{match}" for match in re.findall(r"\bFIG[\s\-–—]*(\d{2,})\b", labels, re.I)}
            visual_element = hits[0].payload["element_id"] if hits else None
            label_supported = visual_element in references
            if len(references) == 1 and visual_element not in references:
                reference, = references
                scoped_label = qm.Filter(must=[*scope.must, qm.FieldCondition(
                    key="element_id", match=qm.MatchValue(value=reference))])
                exact = self.client.query_points(FIGURES, query=visual, using="visual",
                                                 query_filter=scoped_label, limit=2).points
                if len(exact) == 1 and exact[0].score >= .65:
                    hits = exact
                    label_supported = True
            if hits and labels and not label_supported:
                # Low-resolution labels sometimes lose a digit. Use the other
                # printed words as a second signal, within the same access scope.
                words = topic(re.sub(r"\bFIG[\s\-–—]*\d+\b", "", labels, flags=re.I))
                sparse = lexical(labels)
                if len(words) >= 2 and sparse.indices:
                    related = self.client.query_points(FIGURES, query=sparse, using="lexical",
                                                       query_filter=scope, limit=8).points
                    if related:
                        candidates = qm.Filter(must=[*scope.must, qm.HasIdCondition(
                            has_id=[hit.id for hit in related])])
                        reranked = self.client.query_points(FIGURES, query=visual, using="visual",
                                                           query_filter=candidates, limit=8).points
                        def overlap(hit):
                            return len(words & topic(hit.payload["text"]))

                        qualified = [hit for hit in reranked if hit.score >= .65
                                     and overlap(hit) >= 2 and overlap(hit) > overlap(hits[0])]
                        if qualified:
                            hits = [max(qualified, key=lambda hit: (overlap(hit), hit.score))]
            timings["visual_qdrant_seconds"] = perf_counter() - started
            return [{**hit.payload, "visual_match": True, "visual_score": hit.score,
                     "clip_only_element": visual_element} for hit in hits]
        finally:
            if os.getenv("MAINTIDOC_LOW_MEMORY") == "1":
                self.encoders.__dict__.pop("image_model", None)

    def search(self, query, photo=None, limit=6, *, documents=(DOCUMENT,), warnings=None, timings=None, ranker=None):
        scope = self.scope(documents)
        if scope is None or limit < 1:
            return []
        timings = {} if timings is None else timings
        codes = set(EXACT.findall(query.upper()))
        started = perf_counter()
        semantic = self.encoders.texts([query])[0]
        timings["dense_seconds"] = perf_counter() - started
        started = perf_counter()
        sparse = lexical(query)
        candidates = {}
        fusion = Counter()
        visual_match = None
        procedures = set()
        for collection in (TEXT, FIGURES):
            if not self.client.collection_exists(collection):
                continue
            queries = {"semantic": semantic}
            if sparse.indices:
                queries["lexical"] = sparse
            if collection == FIGURES and photo is not None:
                try:
                    visual_started = perf_counter()
                    queries["visual"] = self.encoders.images([photo])[0]
                    timings["clip_seconds"] = perf_counter() - visual_started
                except (OSError, RuntimeError, ValueError, ImportError):
                    if warnings is None:
                        raise
                    warnings.append("La recherche par similarité d’image est indisponible.")
            if codes:
                exact_scope = qm.Filter(must=[*scope.must, qm.FieldCondition(
                    key="element_id", match=qm.MatchAny(any=sorted(codes)))])
                hits, _ = self.client.scroll(collection, scroll_filter=exact_scope, limit=50)
                for hit in hits:
                    candidates[hit.id] = hit.payload
            if collection == TEXT and sparse.indices:
                # Section headings describe procedural intent more precisely than incident mentions.
                procedure_scope = qm.Filter(must=[*scope.must, qm.FieldCondition(
                    key="kind", match=qm.MatchValue(value="procedure"))])
                hits = self.client.query_points(collection, query=sparse, using="lexical",
                                                query_filter=procedure_scope, limit=8).points
                terms = topic(query)
                for hit in hits:
                    if len(terms & topic(hit.payload.get("procedure_title", ""))) >= 2:
                        procedures.add(hit.id)
                        candidates[hit.id] = hit.payload
            for name, vector in queries.items():
                hits = self.client.query_points(collection, query=vector, using=name,
                                                query_filter=scope, limit=8).points
                if name == "visual" and hits:
                    visual_match = hits[0].id
                for rank, hit in enumerate(hits, 1):
                    candidates[hit.id] = hit.payload
                    fusion[hit.id] += 1 / (20 + rank)
        timings["fusion_seconds"] = perf_counter() - started - timings.get("clip_seconds", 0)
        if not candidates:
            return []
        def exact(key):
            row = candidates[key]
            return int(row["element_id"] in codes or
                       ("ALARM-TAB-01" in codes and row["element_id"].startswith("AL-")))

        shortlist = sorted(candidates, key=lambda key: (exact(key), key in procedures, fusion[key]),
                           reverse=True)[:14]
        values = [f'{candidates[key]["heading"]} {candidates[key]["text"]}' for key in shortlist]
        started = perf_counter()
        scores = dict(zip(shortlist, (ranker or self.encoders.rank)(query, values)))
        timings["rerank_seconds"] = perf_counter() - started
        ranked = sorted(shortlist, key=lambda key: (exact(key), key in procedures, scores[key], fusion[key]),
                        reverse=True)
        selected = ranked[:limit]
        if visual_match is not None:
            # The text reranker cannot compare pixels. Preserve the nearest image as evidence.
            ordered = [visual_match] + [key for key in ranked if key != visual_match]
            selected = sorted(ordered, key=exact, reverse=True)[:limit]
        figure = visual_match or next((key for key in ranked if candidates[key]["kind"] == "figure"), None)
        if figure and figure not in selected and (photo is not None or re.search(r"figure|schéma|schema|diagram", query, re.I)):
            if not exact(selected[-1]):
                selected[-1] = figure
        if os.getenv("MAINTIDOC_LOW_MEMORY") == "1":
            for model in ("text_model", "image_model", "reranker"):
                self.encoders.__dict__.pop(model, None)
        return [{**candidates[key], "rank_score": float(scores[key]) if key in scores else None,
                 "visual_match": key == visual_match} for key in selected]

    def current(self, rows, documents):
        registry = self.documents()
        return all(row["document_id"] in documents
                   and registry.get(row["document_id"], {}).get("generation") == row["generation"]
                   for row in rows)

    def source_path(self, row, documents=(DOCUMENT,), *, image=False):
        if not self.current([row], documents):
            raise PermissionError("Source inaccessible ou révision remplacée.")
        filename = row["image"] if image else "source.pdf"
        if image and not re.fullmatch(r"(?:p\d+-)?FIG-\d+\.png", filename):
            raise PermissionError("Identifiant de figure invalide.")
        path = self.root / "assets" / row["generation"] / filename
        if self.publications:
            entry = self.documents().get(row["document_id"], {})
            if entry.get("generation") != row["generation"]:
                raise PermissionError("Révision remplacée.")
            return self.publications.materialize(path, entry.get("asset_checksums", {}).get(filename))
        return path

    def image_path(self, row, documents=(DOCUMENT,)):
        return self.source_path(row, documents, image=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Indexe le manuel SAN dans Qdrant.")
    parser.add_argument("pdf", type=Path, nargs="?", default=MANUAL)
    parser.add_argument("--document-id", default=DOCUMENT)
    parser.add_argument("--revision")
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    index = Index()
    try:
        result = (index.remove(args.document_id) if args.remove else
                  index.index(args.pdf, document_id=args.document_id, revision=args.revision))
        print(json.dumps(result, indent=2))
    finally:
        index.client.close()
