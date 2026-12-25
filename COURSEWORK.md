# MaintiDoc coursework extension

MaintiDoc covers two fictional simulator families. The original SAN-LAB 2000 manual, its identifiers, and the French Streamlit walkthrough remain available. CLIM-LAB 1000 is a fictional environmental monitoring console. Its documents contain invented observations for coursework.

## Corpus and experiment

The corpus has 33 documents. The supplied SAN manual and 16 synthetic SAN records cover storage. Another 16 synthetic records cover CLIM. Each generated PDF contains five referenceable observations and two labeled figures. The manifest records the equipment family, document ID, SHA-256 digest and exact split. [Corpus manifest](data/coursework/v1/manifest.json) · [150 scenarios](evaluation-data/coursework-v1.json)

| Split | Generated documents | Use |
| --- | ---: | --- |
| Train | 20, ten per family | 1,000 generated pairwise questions with a positive reference and a same-family, same-field negative passage |
| Validation | 4, two per family | 200 pairwise comparisons for the fitted head |
| Test | 8, four per family | 40 separately phrased retrieval questions and 30 derived figure crops |

The pair builder verifies label membership against the published PDF passages. The question templates are synthetic and the supervision is checked programmatically. The documents and paraphrase templates used by the ranking test are held apart from the training rows. The original SAN manual retains its published 12-case baseline and is outside the pairwise training data.

| Ranker | Recall@5 | nDCG@5 | MRR@10 |
| --- | ---: | ---: | ---: |
| Reciprocal rank fusion | 0.875 | 0.604 | 0.530 |
| Base BGE-M3 INT8 | 1.000 | 0.841 | 0.788 |
| Trained pairwise head | 0.750 | 0.547 | 0.513 |

All three rankings used the same 40 held-out questions and shortlist. The trained head used frozen MiniLM cosine similarity and lexical overlap features. Its pair-order accuracy was 99% on the 200 validation examples. Base BGE remains the application default because it gave higher held-out retrieval scores. [Ranking data and metrics](evaluation-data/results/coursework-ranking-v1.json)

Use a separate index directory without a running app holding the embedded Qdrant lock. The ranking command produces the exact training and validation JSONL in ignored storage unless you select another output location.

```powershell
$env:MAINTIDOC_DATA = Join-Path (Get-Location).Path '.maintidoc/coursework-check/index'
$env:OMP_THREAD_LIMIT = '1'
& $python -m maintidoc.coursework generate
& $python -m maintidoc.coursework index
& $python -m maintidoc.coursework_eval ranking --output .maintidoc/coursework-ranking-v1.json
& $python -m maintidoc.coursework_eval scenarios --output .maintidoc/coursework-scenarios-v1.json
& $python -m maintidoc.track .maintidoc/coursework-scenarios-v1.json
```

The 150-case run checks 40 cited text responses, 30 transformed figure queries, 20 MCP reads, 20 clarification requests, 20 access and approval cases, and 20 document, OCR and MCP instruction-injection cases. It uses real Qdrant, CLIP, MiniLM, Tesseract and MCP/SQLite. It uses controlled generation for the negative cases and measures figure retrieval independently from vision generation. The original 12 live answers and browser vision check provide separate model evidence.

| Scenario type | SAN | CLIM |
| --- | ---: | ---: |
| Cited documentary answer | 20/20 | 20/20 |
| Transformed figure retrieval | 15/15 | 15/15 |
| MCP read | 10/10 | 10/10 |
| Clarification | 10/10 | 10/10 |
| Access and approval | 10/10 | 10/10 |
| Document, OCR or MCP instruction injection | 10/10 | 10/10 |

All 150 frozen synthetic cases passed. CLIP alone returned the correct reference first on 11 of 30 crops. Scoped OCR label evidence alongside CLIP raised figure retrieval to 30 of 30. These crops preserve simulator labels and layout, so the result measures this generated gallery. The suite median was 0.373 seconds and p95 was 3.826 seconds, including MCP and real OCR. The suite timing is separate from real Ollama generation latency. [Case results](evaluation-data/results/coursework-scenarios-v1.json)

On a confirmed figure request, the app compares the upload against scoped figures. Readable labels help distinguish visually similar diagrams. The app confirms the match after a usable vision response. Ambiguous or mismatched uploads request clarification.

## Native and separate service deployments

The Windows setup and single-container demo use embedded Qdrant and local files. The service deployment adds FastAPI, shared Qdrant, PostgreSQL publication metadata and a private MinIO bucket. Streamlit and FastAPI use the same workflow and SQLite maintenance store. Vector writes and object upload complete before PostgreSQL publishes the active revision. Failed updates leave the previous revision available. The local snapshot cache is checked against object checksums.

Both clients require the same hashed account file when deployed through Compose. Run `python -m maintidoc.access --coursework` in an isolated `MAINTIDOC_DATA` directory to provision reader and technician accounts. In coursework mode the default reader sees SAN documentation and the technician can select either family. Set `MAINTIDOC_COMPOSE_ACCOUNTS` to the hashed account file. Put the three storage secret files in `.maintidoc/deployment` with the names in `compose.deployment.yaml`, or set the secret-file overrides. Use high-entropy secrets and restrict access to the directory.

```powershell
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml config --quiet
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml build
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml up -d metadata objects vectors
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml run --rm app python -m maintidoc.coursework index
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml run --rm app python -m maintidoc.health --account reader
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml up -d app api
docker compose -p maintidoc-submit -f compose.yaml -f compose.deployment.yaml ps
```

Compose publishes Streamlit on loopback port 8502 and FastAPI on loopback port 8002. MinIO, PostgreSQL and Qdrant use the Compose network. The service image builds the pinned MinIO Community release from its upstream Go source. [MinIO source release](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)

Ollama remains a host service. `MAINTIDOC_COMPOSE_OLLAMA_URL` can specify its approved host endpoint. To reuse a prepopulated private embedding cache, set `MAINTIDOC_MODEL_CACHE` and `MAINTIDOC_COMPOSE_OFFLINE=1`. The WSL acceptance environment used a separate Linux Docker engine and a local relay from its bridge network to Windows Ollama. For a prepared photo demonstration, set `MAINTIDOC_COMPOSE_KEEP_ALIVE=2m` in Compose. Set `OLLAMA_KEEP_ALIVE=2m` in a shell with a separate native index and run `python -m maintidoc.demo --photo-prewarm --output .maintidoc/vision-prewarm.json` before opening the browser. This offline warmup has its own time allowance. The container retained its 60-second request budget and its first cold vision call reached that limit.

FastAPI uses HTTP Basic credentials with the MaintiDoc username and generated personal key. The local OpenAPI interface is at `http://127.0.0.1:8002/docs`.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Check that a publication is available. |
| `POST /v1/query` | Submit a French question with an equipment ID and optional base64 photo. Returns cited claims or a staged draft. |
| `GET /v1/sources/{document}/{page}/{element}` | Open an authorized PDF or request the cited image with `image=true`. |
| `POST /v1/approvals/{approval_id}` | Send a strict Boolean decision and echo the exact displayed draft. The original authenticated technician owns the request. |

The API applies a 60-second request budget, one active processing slot and a default quota of 30 requests per account per minute. Excess requests receive HTTP 429. Uncompleted work receives HTTP 504 and keeps the slot occupied until the worker exits. The deployment caps API container CPU and memory. A GPU-wide ceiling, concurrent users on shared inference hardware, and the proposed 24 GB GPU target still require checks on a GPU deployment.

## Release evidence

- The clean Windows environment passed dependency checks and 19 regression tests, including Qdrant 1.20.0, exact approval, API authentication, request quotas and timeout handling.
- Docker Engine 29.1.3 and Compose 5.6.0 built the base app and the full service deployment on Ubuntu WSL. The course corpus was indexed with real encoders. The standard readiness command passed for Qdrant, OCR, Ollama and MCP from within the container. A read with an empty local cache restored a PostgreSQL-published PDF from MinIO and verified its checksum.
- Chrome verified the reader restrictions, full path-loss procedure, real figure match, ambiguous-image clarification, technician refusal and exact approved ticket. The first cold container photo reached the 60-second model limit. An offline warmup took 74.034 seconds and the real browser figure check then took 21.224 seconds. The app timeout stayed at 60 seconds. [Chrome rehearsal](evaluation-data/results/coursework-docker-browser-v1.json)
- The deployed API verified the second-family reference and PDF, unauthorized and reader access, a rejected modified draft, exact creation, and idempotent retry. [API rehearsal](evaluation-data/results/coursework-api-v1.json)
- The deployment rejected a mismatched fixture revision. After publishing revision 2.0, all five deployment services restarted using their existing volumes. Chrome showed revision 2.0 and the same approved SAN ticket. The API returned the same approved CLIM ticket. [Docker and storage check](evaluation-data/results/coursework-deployment-v1.json) · [Browser restart](evaluation-data/results/coursework-docker-restart-v1.json) · [API restart](evaluation-data/results/coursework-api-restart-v1.json)
- The expanded run was exported to local MLflow. Its viewer showed the same results and the artifact download matched the evaluated report byte for byte. [MLflow evidence](evaluation-data/results/coursework-mlflow-v1.json)

The Telegram adapter passed its local private-chat, reader-only and service-error checks. Live acceptance still requires an authorized bot token, approved private test chat and corresponding MaintiDoc reader account. Both equipment families use the local simulated maintenance system.
