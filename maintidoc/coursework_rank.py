"""Train a small pairwise reranker and compare on the frozen document holdout."""
import json
import math
from collections import Counter
from hashlib import sha256

import numpy as np

from .coursework import FIELD_NAMES, TRAIN_TEMPLATES
from .retrieval import lexical


def passage(row):
    return f"{row['heading']} {row['text']}"


def data_pairs(manifest, rows, split):
    documents = [item for item in manifest["documents"] if item["split"] == split]
    by_family = {family: [item for item in documents if item["family"] == family]
                 for family in {item["family"] for item in documents}}
    for item in documents:
        relatives = by_family[item["family"]]
        position = relatives.index(item)
        for i, fact in enumerate(item["facts"]):
            positive = rows[fact["element"]]
            for t, template in enumerate(TRAIN_TEMPLATES):
                distractor = relatives[(position + 1 + t % (len(relatives) - 1)) % len(relatives)]
                negative = rows[distractor["facts"][i]["element"]]
                assert positive != negative and item["name"] in positive and item["name"] not in negative
                yield (template.format(name=item["name"], field=FIELD_NAMES[i]), positive, negative)


class Features:
    def __init__(self, encoders, passages):
        self.encoders = encoders
        frequency = Counter(token for text in passages for token in lexical(text).indices)
        self.idf = {token: 1 + math.log((1 + len(passages)) / (1 + count))
                    for token, count in frequency.items()}
        self.vectors = {}
        self.terms = {}

    def cache(self, texts):
        missing = list(dict.fromkeys(text for text in texts if text not in self.vectors))
        if not missing:
            return
        matrix = np.asarray(self.encoders.texts(missing), dtype=np.float32)
        matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
        self.vectors.update(zip(missing, matrix))
        self.terms.update((text, set(lexical(text).indices)) for text in missing)

    def vector(self, query, text):
        query_tokens = self.terms[query]
        shared = query_tokens & self.terms[text]
        total = sum(self.idf.get(token, 1) for token in query_tokens) or 1
        return np.array([self.vectors[query] @ self.vectors[text],
                         len(shared) / max(1, len(query_tokens)),
                         sum(self.idf.get(token, 1) for token in shared) / total])


def metrics(results):
    ranks = [row for row in results if row is not None]
    size = len(results)
    return {"n": size, "recall5": sum(rank <= 5 for rank in ranks) / size,
            "ndcg5": sum(1 / math.log2(rank + 1) for rank in ranks if rank <= 5) / size,
            "mrr10": sum(1 / rank for rank in ranks if rank <= 10) / size}


def compare(index, manifest, scenarios, pair_output):
    grants = {item["document_id"] for item in manifest["documents"]}
    rows = {row["element_id"]: passage(row) for row in index.rows(grants, kind="fact")}
    train = list(data_pairs(manifest, rows, "train"))
    validation = list(data_pairs(manifest, rows, "validation"))
    features = Features(index.encoders, list({p for _, pos, neg in train for p in (pos, neg)}))
    features.cache(text for pair in [*train, *validation] for text in pair)

    def deltas(pairs):
        return np.array([features.vector(q, pos) - features.vector(q, neg) for q, pos, neg in pairs])

    train_x = deltas(train)
    validation_x = deltas(validation)
    weights = np.zeros(train_x.shape[1])
    for _ in range(250):
        probability = 1 / (1 + np.exp(np.clip(train_x @ weights, -30, 30)))
        weights += .5 * (train_x.T @ probability / len(train_x) - .02 * weights)

    pairs = [{"split": tag, "query": query, "positive": pos, "negative": neg}
             for tag, entries in (("train", train), ("validation", validation))
             for query, pos, neg in entries]
    pair_output.parent.mkdir(parents=True, exist_ok=True)
    with pair_output.open("wb") as handle:
        for row in pairs:
            handle.write((json.dumps(row, ensure_ascii=False)+"\n").encode("utf-8"))

    all_results = []
    for case in scenarios["cases"]:
        if case["kind"] != "text":
            continue
        base_scores = {}

        def capture(query, candidates):
            base_scores.update(zip(candidates, index.encoders.rank(query, candidates)))
            return [0.0] * len(candidates)

        q = case["ranking_query"]
        # Same shortlist and candidate corpus for all comparators.
        shortlist = index.search(q, limit=14, documents=grants, ranker=capture)
        features.cache([q, *map(passage, shortlist)])
        orders = {
            "rrf": shortlist,
            "base_bge": sorted(shortlist, key=lambda row: base_scores[passage(row)], reverse=True),
            "adapted": sorted(shortlist, key=lambda row: features.vector(q, passage(row)) @ weights, reverse=True),
        }
        record = {"case": case["id"], "family": case["family"], "gold": case["element"], "ranks": {}}
        for name, ranked in orders.items():
            record["ranks"][name] = next((i for i, row in enumerate(ranked, 1)
                                          if row["element_id"] == case["element"]), None)
        all_results.append(record)
        print(f"{case['id']} ranking {record['ranks']}", flush=True)
    return {"method": "Pairwise logistic ranking head on frozen MiniLM cosine and lexical overlap features.",
            "training_examples": len(train), "validation_examples": len(validation),
            "validation_pair_order_accuracy": float(np.mean(validation_x @ weights > 0)),
            "pair_data_sha256": sha256(pair_output.read_bytes()).hexdigest(),
            "weights": weights.tolist(), "production_reranker": "base_bge",
            "heldout_docs": sorted(case["document"] for case in scenarios["cases"]
                                   if case["kind"] == "text" and case["element"].endswith("1")),
            "heldout_metrics": {name: metrics([row["ranks"][name] for row in all_results])
                                for name in ("rrf", "base_bge", "adapted")}, "cases": all_results}
