# MaintiDoc

MaintiDoc is a French-language maintenance assistant for the fictional SAN-LAB 2000 simulator. It searches text, tables and figures, presents page-level evidence, reads simulated maintenance records, and creates a ticket after a technician approves the displayed draft. The [project brief](data/Projet_IA_Generative_Multimodale_V2.pdf) and [SAN manual](data/Manuel_Maintenance_SAN_Projet_Integrateur.pdf) are included.

The coursework extension adds the fictional CLIM-LAB 1000 family, a 33-document corpus, a 150-case benchmark, and a separate FastAPI deployment using PostgreSQL, MinIO and shared Qdrant. [Coursework setup and results](COURSEWORK.md)

## Start on Windows

Install Python 3.13, Tesseract with `fra` and `eng`, and Ollama. Allow several GB of free storage for Python dependencies and model caches. Use a PowerShell session from the repository root without an existing MaintiDoc account or Qdrant override.

```powershell
python --version
$validation = Join-Path (Get-Location).Path (Join-Path '.maintidoc' ('release-check-' + (Get-Date -Format 'yyyyMMdd-HHmmss')))
python -m venv (Join-Path $validation '.venv')
$python = Join-Path $validation '.venv/Scripts/python.exe'
$env:MAINTIDOC_DATA = Join-Path $validation 'data'
& $python -m pip install -r requirements.txt
& $python -m pip check
tesseract --list-langs
ollama pull qwen3-vl:2b
ollama pull qwen2.5:0.5b
$env:OLLAMA_TEXT_MODEL = 'qwen2.5:0.5b'
& $python -m unittest discover -s tests -v
& $python -m maintidoc.access
$env:MAINTIDOC_ACCOUNTS = Join-Path $env:MAINTIDOC_DATA 'accounts.json'
& $python -m maintidoc.retrieval
& $python -m maintidoc.health --account reader
& $python -m streamlit run app.py --server.port=8503
```

Open the isolated app on [port 8503](http://127.0.0.1:8503). FastEmbed downloads multilingual MiniLM, CLIP B/32 vision and BGE-M3 INT8 on first use. `FASTEMBED_CACHE_PATH` points to a reusable cache. With a populated cache, `HF_HUB_OFFLINE=1` skips network metadata checks. The release records the exact Python packages and Ollama digests. [Release environment](evaluation-data/results/release-environment.json)

The runtime directory contains the registry, PDF and figure snapshots, embedded Qdrant, SQLite, and account configuration. The default is `.maintidoc`. On a memory-constrained host, set `MAINTIDOC_LOW_MEMORY=1`, `OLLAMA_KEEP_ALIVE=0`, `OLLAMA_NUM_CTX=2048`, and `OMP_THREAD_LIMIT=1`. `OLLAMA_VISION_NUM_CTX` can set the separate vision context, which defaults to at least 4096 tokens. Confirmed figure checks send one image with a maximum edge of 512 pixels and one caption. OCR and CLIP still receive the larger normalized upload. Reloading models trades latency for memory.

## Demo accounts and document access

The default Streamlit listener is loopback-only. Shared listeners require configured accounts. Provision two demo accounts in a fresh data directory.

```powershell
if (-not $env:MAINTIDOC_DATA) { $env:MAINTIDOC_DATA = Join-Path (Get-Location).Path '.maintidoc' }
& $python -m maintidoc.access
$env:MAINTIDOC_ACCOUNTS = Join-Path $env:MAINTIDOC_DATA 'accounts.json'
& $python -m maintidoc.health --account reader
```

When using the default data directory, set `MAINTIDOC_ACCOUNTS` to the absolute path of `.maintidoc/accounts.json`. Read the initial keys privately from `login-keys.json`. The application only needs the hashed account file. To rotate keys, generate replacement files in a fresh private directory and publish the new account file to the configured location. Reassign allowed documents and roles before switching over. A changed key invalidates an existing login, and the app and service reload roles and document grants when making access decisions.

Each account record has a `role` of `reader` or `technician`, a `sha256` of its high-entropy key, and an optional `documents` list. An omitted list grants `SAN-MAN-001`. An empty list grants no documents. A technician with both `SAN-MAN-001` and `SAN-DEMO-002` can demonstrate scoped retrieval. A ticket that quotes a restricted source requires that document grant to appear in open tickets. Keep the service on a trusted host and use authenticated TLS infrastructure for any shared deployment.

## Indexing and revisions

The registry records each active document generation, printed revision, PDF fingerprint, extraction version and encoder signature. Indexing the same content and settings is a no-op after checking the published snapshot and vector counts. The index publishes the new generation after extraction and both collections succeed. A failed update keeps the active publication.

The release expects extraction version 3. A legacy installation receives an incompatibility message from readiness and search. Stop processes using the embedded index, back up the private data directory, set `MAINTIDOC_DATA` to its absolute path, and run the index commands for each active document using its original document ID and printed revision. Confirm the new extraction version in the CLI output and run readiness before reopening Streamlit. For an isolated rehearsal, use a backup copy of the registry, assets and Qdrant storage with a separate account file and ticket database. [Migration evidence](evaluation-data/results/release-migration-v2.json)

```powershell
& $python -m maintidoc.retrieval
& $python evaluation-data/create_fixture.py .maintidoc/demo-note-v1.pdf
& $python -m maintidoc.retrieval .maintidoc/demo-note-v1.pdf --document-id SAN-DEMO-002 --revision 1.0
& $python evaluation-data/create_fixture.py .maintidoc/demo-note-v2.pdf --revision 2.0
& $python -m maintidoc.retrieval .maintidoc/demo-note-v2.pdf --document-id SAN-DEMO-002 --revision 2.0
& $python -m maintidoc.retrieval --remove --document-id SAN-DEMO-002
```

For embedded Qdrant, stop Streamlit and Telegram before reindexing or starting another process that opens the index. For multiple processes, set `QDRANT_URL` and optionally `QDRANT_API_KEY`. Workers serving the same registry must share the same data directory and filesystem lock semantics. API clients scope points to allowed active generations before ranking. Replacement and removal take effect for new queries immediately. Old and failed generations remain on disk for in-flight consistency and operator inspection. Retire that storage according to the deployment’s retention policy.

The SAN table and procedure layouts use page coordinates aligned to revision 1.1. Other PDFs support paragraph extraction, scanned-page OCR and images with nearby `FIG-<number>` captions. A changed SAN layout or a gridless, multi-column, or complex scanned table needs extraction review and possibly its own layout profile. Verify the printed ID, revision, page labels and procedure text before publishing a real document.

## Workflow and operations

1. PyMuPDF and Tesseract extract evidence. Qdrant keeps text and figures in separate persistent collections. Dense and lexical retrieval use reciprocal rank fusion and multilingual BGE reranking. CLIP supplies a separate visual match for an uploaded photo.
2. LangGraph routes the question and verifies literal citations against scoped passages. Unambiguous alarm and procedure matches use the complete source directly. A table example preserves row order and cites each field. A confirmed figure requires agreement between the requested reference, the nearest permitted CLIP result, and the vision response. A mismatch prompts clarification.
3. The local MCP server exposes `get_equipment_history`, `get_open_tickets`, and `create_ticket`. The exact draft, owning technician session and request ID are bound to approval. The write checks the current role and document grants and is transactional and idempotent. Pending approval is valid for 15 minutes and is tied to the service instance. After a restart, prepare a new draft for an unapproved request. An already approved request can be retried by the same authenticated session within its approval window, and a committed request returns its existing ticket. An application restart ends the browser session, but completed tickets remain in open tickets.
4. Routine web logs include the role, duration, source count and whether a draft was staged. SQLite records the actor, request ID, timestamp and write outcome. Store the ticket database privately because its ticket records contain the approved description.

Use `python -m maintidoc.health` before starting Streamlit to check the embedded index, Ollama model availability, OCR and MCP. Add `--account reader` when accounts are enabled. `--web-url http://127.0.0.1:8501` also checks Streamlit HTTP health. With a running embedded app, check the HTTP endpoint separately or point the readiness command at a shared Qdrant service. On errors, check the data directory, process holding the Qdrant lock, model names and free memory before starting a new service.

When Ollama times out on a photo, the app can still show the supported source caption or ask for the missing reference. Check the Ollama server log for context or memory errors. The OCR and CLIP stages can be validated independently with the demo report.

The local preview still supports `python preview.py --index` and `python -m streamlit run preview.py`. It uses text and OCR with the cached MiniLM encoder, and its separate data directory defaults to `.maintidoc/preview`. Set `MAINTIDOC_PREVIEW_DATA` to override that directory.

## Evaluation and telemetry

```powershell
& $python -m unittest discover -s tests -v
& $python -m maintidoc.evaluate
& $python -m maintidoc.evaluate --unranked
& $python -m maintidoc.evaluate --adapted
& $python -m maintidoc.demo --output .maintidoc/evaluation-current.json
& $python -m maintidoc.demo --photo-profile --output .maintidoc/photo-profile.json
& $python -m pip install mlflow-skinny==3.18.0
& $python -m maintidoc.track .maintidoc/evaluation-current.json
```

The regression suite uses the real PDF, local Qdrant, LangGraph and MCP stdio, with deterministic encoder and model doubles where specified. Set `MAINTIDOC_TEST_QDRANT_URL` to an isolated, compatible Qdrant instance to enable the HTTP integration case. The demo uses real models and isolated ticket data. `MAINTIDOC_DATA` should point to the index being evaluated. Use a separate data directory for offline evaluation while Streamlit holds an embedded index lock. [Evaluation report](EVALUATION.md) · [Versioned cases](evaluation-data/scenarios-v1.json) · [Defense walkthrough](DEMO.md)

MLflow records metrics, versions and a per-case report in `.maintidoc/mlruns` by default. For the Windows viewer, install `mlflow==3.18.0`, `waitress==3.0.2` and `graphql-core==3.2.6` in the viewer environment. The GraphQL dependency pin is needed for this release's run details page. Set `MLFLOW_ALLOW_FILE_STORE=true` and run `python -m mlflow ui --backend-store-uri .maintidoc/mlruns --host 127.0.0.1 --port 5000 '--waitress-opts=--threads=2'`. Set `MLFLOW_TRACKING_URI` only for an approved tracking destination. [Verified release run](evaluation-data/results/release-mlflow-v2.json)

## Telegram and Docker

For the text-only Telegram pilot, configure `TELEGRAM_BOT_TOKEN`, comma-separated private `TELEGRAM_CHAT_IDS`, and an account named `telegram-<chat_id>` with reader grants for each approved chat. Run `python -m maintidoc.telegram`. Telegram is forced to the reader role. For concurrent use with Streamlit, configure a shared Qdrant service and shared assets. Keep the token out of command history and logs.

Compose provides the Streamlit container, Tesseract, MCP stdio, embedded Qdrant, corpus storage and a model cache. Ollama runs on the host and must be reachable from the container. Provision `.maintidoc/accounts.json` for the Compose secret and pull `qwen3-vl:2b` and `qwen2.5:0.5b` on the host.

```powershell
docker compose config --quiet
$env:MAINTIDOC_COMPOSE_ACCOUNTS = $env:MAINTIDOC_ACCOUNTS
docker compose -p maintidoc-release build
docker compose -p maintidoc-release run --rm app python -m maintidoc.retrieval
docker compose -p maintidoc-release run --rm app python -m maintidoc.health --account reader
docker compose -p maintidoc-release up -d
docker compose -p maintidoc-release ps
docker compose -p maintidoc-release logs app
Invoke-WebRequest http://127.0.0.1:8502/_stcore/health
```

Open the app at [port 8502](http://127.0.0.1:8502). Stop the app before reindexing its embedded volume. Set `MAINTIDOC_MODEL_CACHE` to reuse an existing compatible cache. After restarting the app, verify the same revised index and open ticket through the browser. The isolated native checks do not require Docker. See the evaluation report for the observed Compose and Docker engine status.
