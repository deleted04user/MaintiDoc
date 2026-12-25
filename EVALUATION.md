# MaintiDoc validation

The original 12-question audit and native release evidence are preserved below. The expanded coursework results, deployment and remaining live checks are reported separately. [Coursework extension](COURSEWORK.md)

## Historical audit at the start of release validation

This section preserves the earlier audit and its original baselines. Release work started on `main` at `4441c9fbbcffb7e12243527cb90998255dbea068` with substantial implementation and evidence already in the working tree. The Windows host had an Intel Core Ultra 5 125H, 16 GB RAM, Python 3.13.14, Tesseract with French and English, and Ollama 0.32.5. The runs used multilingual MiniLM L12 v2, CLIP ViT-B/32 vision, BGE-M3 INT8, Qwen2.5 0.5B for text, and Qwen3-VL 2B for images. The corpus was the supplied fictional SAN manual revision 1.1, with 67 elements including five figures. The restricted synthetic fixture was used separately for document and revision checks.

## The path-loss regression

The printed heading on page 3 starts at 502.595 points. The previous extraction window started at 503 and captured the body and reference in `DIAG-FC-01` while placing the heading in `P3-2`. The archived Q09 ranked `P3-2` first and omitted `DIAG-FC-01` from the first ten. Its answer cited the title and a related incident.

The page labels Q09 with `DIAG-FC-01`. That historical relevance label was correct. The revised extractor joins section headings with their body and preserves legacy IDs. Heading terms also participate in a scoped procedure lookup. The workflow can return the complete cited section directly. The five acceptance facts are the scope of the affected server and volume, host logs and path state, ports and both switches, WWPN and zoning comparison, and approval before any modification.

## Measurement definitions

- Recall@5 is the fraction of distinct expected evidence groups retrieved at ranks 1–5. Alternatives within a group count once, and separate groups represent complementary evidence. nDCG@5 discounts the first hit for each group by its rank. MRR@10 uses the reciprocal rank of the first expected hit. Retrieval order breaks scoring ties. An absent group earns zero.
- The twelve primary relevance annotations are held fixed for comparison with the historical benchmark. Q02 has an additional acceptable answer source in the glossary, while the historical retrieval label stays FIG-02. Device photos, access controls, ambiguous requests and maintenance actions have separate outcomes.
- The answer rubric checks expected literal facts, document evidence IDs and whether displayed statements match the supplied excerpts. A case is complete when all rubric facts are present with expected citations. Read partial cases in the per-case output to distinguish retrieval misses, unsupported synthesis, weak excerpts and conservative clarification. The rubric covers the reference manual and is deliberately narrow.
- Retrieval cold means the first in-process query with the model resources initially unloaded. Subsequent queries use the same process and filesystem cache. In low-memory mode the application drops model objects between searches. End-to-end time includes retrieval, orchestration and generation or fallback, excluding human approval. p95 uses the nearest rank. Generation entries record individual Ollama calls, including structured-response errors.
- The shipped experimental head used eight training pairs from this manual. Q09 and Q11 have close counterparts in the old tuning set and are excluded from the ten-case head comparison. The current tuning script omits those pairs. No new weights were fitted.

## Historical validation commands

Run the commands from the repository root with the isolated data directories and model settings described in the [README](README.md).

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m unittest discover -s tests -v
$env:MAINTIDOC_TEST_QDRANT_URL = 'http://127.0.0.1:16333'
& $python -m unittest discover -s tests -v
& $python -m maintidoc.retrieval
& $python -m maintidoc.health --web-url http://127.0.0.1:8501
& $python -m maintidoc.demo --output .maintidoc/validation/final-live.json
& $python -m maintidoc.evaluate --unranked
& $python -m maintidoc.evaluate
& $python -m maintidoc.evaluate --adapted
& $python -m maintidoc.track .maintidoc/validation/final-live.json
docker compose config --quiet
docker version
git diff --check
```

The baseline was run from the archived clean checkout with the same evaluation driver and an isolated copy of the original index. The baseline answer run resumed from its saved per-case record after the driver was corrected to handle the baseline citation-review call.

The full browser rehearsal used `python evaluation-data/rehearse_web.py --keys <demo>/login-keys.json --photo <active-assets>/FIG-02.png --browser-path "C:/Program Files/Google/Chrome/Application/chrome.exe" --output .maintidoc/validation/web-evidence.json`. The post-restart check used `--persisted-only` in place of `--photo`. The companion [demo instructions](DEMO.md) include the commands to resolve those paths.

## Retrieval results

| Run | Recall@5 | nDCG@5 | MRR@10 | Mean retrieval |
| --- | ---: | ---: | ---: | ---: |
| Historical base, 12 questions | 0.917 | 0.850 | 0.819 | 8.723 s |
| Fresh baseline, original index | 0.917 | 0.850 | 0.819 | 15.904 s |
| Fresh final, rebuilt index | 1.000 | 0.933 | 0.903 | 13.402 s |

The fresh baseline had a first query of 15.600 s and subsequent median and p95 of 16.100 and 16.430 s over 11 cases. The final run measured 11.340 s first and 13.080 and 16.050 s subsequently. The low-memory setting and concurrent local validation affect wall-clock timing. Historical timings came from a separate run. The original labels and PDF were held fixed. Q09 moved from outside the first ten to rank 1.

| Final index, held-out subset | Recall@5 | nDCG@5 | MRR@10 | Mean over 10 cases |
| --- | ---: | ---: | ---: | ---: |
| RRF, with exact references and procedure headings | 0.850 | 0.681 | 0.660 | 0.228 s |
| BGE-M3 INT8 | 1.000 | 0.920 | 0.883 | 8.908 s |
| Existing adapted head | 1.000 | 0.920 | 0.883 | 9.409 s |

The ranker comparison kept model sessions resident. The adapted head had identical held-out retrieval metrics and higher observed mean retrieval time. The default remains the base reranker. The [fusion](evaluation-data/results/rank-rrf.json), [base](evaluation-data/results/rank-base.json) and [adapted](evaluation-data/results/rank-adapted.json) runs include all twelve cases.

## Real answers and latency

| Measure | Fresh baseline | Fresh final |
| --- | ---: | ---: |
| Complete answers with rubric-supported citations (12 questions) | 4 | 7 |
| Path-loss facts supplied (5 required) | 0 | 5 |
| Path-loss end-to-end time | 61.647 s | 26.494 s |
| End-to-end median / p95 (12 each) | 54.136 / 94.600 s | 49.865 / 89.170 s |
| Model call median / p95 | 17.933 / 45.552 s (23 calls) | 20.562 / 44.444 s (18 calls) |

The historical median answer time was approximately 29.5 s under a different run. The final p95 exceeded the project brief’s 30-second target. Both fresh answer runs used `OLLAMA_KEEP_ALIVE=0` and requested model unload between calls. The final workflow also measured retrieval during the end-to-end run, with a median of 16.048 s and p95 of 26.470 s over all twelve cases.

Q01 included the expected fabric fact but failed the citation rubric. Q02, Q07, Q11 and Q12 missed their expected answer facts despite improved retrieval. The open-ended answers still need a stronger evidence selection and synthesis pass. Exact AL-01, the history example, and the five-step path-loss procedure passed. The per-case results distinguish literal excerpts from expected-answer evidence and identify model response failures. [Fresh baseline](evaluation-data/results/baseline-live.json) · [Fresh final](evaluation-data/results/final-live.json)

## Acceptance coverage and remaining limits

- Embedded Qdrant and the Windows Qdrant HTTP server passed the deterministic scope and revision checks. The server test used Qdrant 1.18.3 and qdrant-client 1.20.0. The client emitted its minor-version compatibility warning, and the tested HTTP operations passed. Use matching client and server versions for a shared deployment.
- The original six tests passed before edits. The final sixteen-test suite passed with the isolated Qdrant HTTP server enabled. It exercised extraction, both path-loss questions, irrelevant literal citations, single-image model requests, dependency failures, ACL filtering including restricted ticket excerpts, revision rollback, refusal, exact creation, concurrent retries and restart behavior. The model and encoder doubles in this suite provide deterministic stimuli. Qdrant and MCP stdio were real. [Qdrant 1.18.3 release](https://github.com/qdrant/qdrant/releases/tag/v1.18.3)
- The native Chrome run passed reader alarm and citation, path loss, reader write denial, uploaded FIG-02 preview, photo clarification, technician history, refusal with no ticket, exact approved draft in open tickets, and ticket visibility after restarting Streamlit. The synthetic second PDF was also indexed with real encoders, updated to revision 2.0, scoped to its grant, and removed from query results through the CLI. [Browser checks](evaluation-data/results/web-native.json)
- The Docker Compose configuration parsed. Docker Desktop reported `open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.` The default Docker context also lacked its engine pipe. Clean build, container model reachability, persistence and restart acceptance remain pending on a working Docker host.
- The Telegram adapter passed private-chat allowlist, reader restrictions and source-reference tests. A bot token and approved live chat were unavailable. The external maintenance connector remains the local SQLite simulator.
- The evaluation covers the supplied manual and versioned scenarios, with one second synthetic document for ACL and ingestion checks. The project brief’s larger corpus and 150-case evaluation target remain outside the measured sample. Model quality, latency and deployment claims apply only to observed runs.

## Visual and tracking results

All three degraded crops retrieved their matching figure first. For the same generic question without a photo, the first result was FIG-01, which matched none of those three targets. The ambiguous QLogic photograph and synthetic unrelated image prompted clarification. On the confirmed FIG-02 case, the model initially rejected a 3,036-token request against a 2,048-token context. The subsequent change gives photo requests a separate context setting, one image, and the explicitly requested source excerpts. The direct one-image Ollama probe returned a structured claim. The final application-level probe reached its 60-second Ollama timeout and supplied the supported figure caption and page 3 citation through the fallback. Full VLM response latency remains a limitation on this Windows host. [Photo recheck](evaluation-data/results/vision-recheck.json)

The local SQLite/MCP demo returned four historical interventions, held the draft until decision, created zero tickets after refusal, and created one exact ticket after approval. The same request returned the existing ticket after the maintenance service restarted.

Both earlier reports were exported to MLflow with metrics and per-case artifacts. Their runs were visible in the Model training view of the local tracking app. [Historical MLflow runs](http://127.0.0.1:5000/#/experiments/357857604623351859/runs?workflowType=machine_learning)

## Release verification and scope

The release uses extraction version 3. It adds table identity, title, and row order to the existing row IDs and stores figure captions separately from OCR. The clean install uses Python 3.13.14 without inherited packages. Both the core install and the separate Playwright and MLflow extras passed `pip check`. Qdrant 1.20.0 passed the shared-service integration case with client 1.20.0. The environment record includes the resolved packages, OCR languages and Ollama digests. [Release environment](evaluation-data/results/release-environment.json)

The default legacy manifest contained neither a printed revision nor an extraction version. The isolated copy failed readiness with reindex guidance. The CLI published revision 1.1 with extraction version 3 and 67 elements. An attempted revision 9.9 failed validation and left that generation active. A new process passed readiness and returned AL-01 and all five steps of DIAG-FC-01. The existing app and default data directory were left running. [Migration evidence](evaluation-data/results/release-migration-v2.json)

| Earlier answer failure | PDF and release behavior |
| --- | --- |
| Q01 · two fabrics | P2-2 on page 2 states that the independent FC fabrics connect the hosts and array ports. The revised answer rubric accepts that paragraph. The unchanged retrieval rubric requires both complementary diagrams. |
| Q02 · zoning | LEXIQUE-FC-3 on page 3 defines port visibility within a fabric. FIG-02 on the same page labels the zones beside the two switches. The revised answer rubric requires the definition. The unchanged retrieval label is FIG-02. |
| Q07 · before a ticket | PROC-SAN-01 on page 6 is an ordered procedure. The workflow returns the entire section for an unambiguous pre-action checklist, including date/time, scope, evidence, limitations and hypotheses. The routing distinguishes a documentary question about preparing a ticket from an explicit request to prepare one. |
| Q11 · capacity alarm | AL-04 on page 5 gives low free capacity and the advice to consult trends and capacity policy. A unique meaning match uses the alarm row directly. |
| Q12 · example ticket | Page 7 has an example table with five rows. The workflow groups the permitted rows by published generation, page and table and preserves their printed order. The revised answer rubric requires all five row citations. |

The generic model fallback now asks for clarification when model excerpts fail validation. Exact references can still show the scoped manual excerpt. A figure match requires CLIP agreement with the explicit reference and one structured vision decision. The app emits the verbatim manual caption as the cited claim. A failed model request can display the caption with a visible fallback notice, and an unconfirmed match asks for another view or a clearer reference.

### Release answer and retrieval results

| Measure | Archived baseline | Previous final | Release |
| --- | ---: | ---: | ---: |
| Recall@5 / nDCG@5 / MRR@10, fixed relevance labels | 0.917 / 0.850 / 0.819 | 1.000 / 0.933 / 0.903 | 1.000 / 0.933 / 0.903 |
| Complete answers, original rubric | 4/12 | 7/12 | 11/12 |
| Complete answers, revised rubric applied to all runs | 4/12 | 8/12 | 12/12 |
| End-to-end median / p95, 12 cases each | 54.136 / 94.600 s | 49.865 / 89.170 s | 0.013 / 21.666 s |

The release evaluation used the real embeddings, base BGE reranker, OCR, Ollama and simulated MCP service. The answer workflow used structured sources for unambiguous lookups. Q01 made one text model request, then used the independently selected overview paragraph after the generation failed citation validation. Q06 gave the supported caution and asked for the alarm code and panel context. The full-run p95 reflects this fixture workload and its direct lookup coverage. [Per-case release run](evaluation-data/results/release-live-v2.json)

The manual review checked every displayed citation in the 12 release answers against the printed PDF or diagram. All 17 of 17 supported their attached statements, exceeding the proposed 90% target on this sample. Q06 was a useful partial abstention with one supported citation. The separately profiled FIG-02 caption also supported its displayed claim and is outside the 17-citation denominator. The figure OCR renders the printed `Zones A` label as `Zones À`. The source preview shows the printed label. This single-manual sample cannot establish a population citation-support rate. [Manual citation review](evaluation-data/results/release-citation-review.json)

### Latency and photo profile

| Profile | Requests | Median | p95 | Timeouts |
| --- | ---: | ---: | ---: | ---: |
| Simple lookup, fresh process per case | 3 | 0.013 s | 0.016 s | 0/3 |
| Simple lookup, immediate same-process repeat | 3 | 0.008 s | 0.009 s | 0/3 |
| Full 12-case answer run | 12 | 0.013 s | 21.666 s | 0/12 |
| Confirmed FIG-02, cold single image | 1 | 45.398 s | 45.398 s | 0/1 |
| Confirmed FIG-02, identical warm repeat | 1 | 2.688 s | 2.688 s | 0/1 |

The simple profile was fixed before measurement as Q02, Q05 and Q11. Each run starts timing after opening the scoped Qdrant client. The first request starts in a fresh Python process, and neither request loads an encoder or invokes Ollama. The CPU result meets the 30-second target for that profile. The full benchmark separately ran the 12 fixed retrieval queries with base BGE and used low-memory mode, a 2,048-token text context and `OLLAMA_KEEP_ALIVE=0`. [Simple profile](evaluation-data/results/release-simple-v2.json)

The current photo profile used Qwen3-VL 2B on CPU, a 4,096-token vision context, a 60-second model timeout, and `OLLAMA_KEEP_ALIVE=2m`. The 1,090 × 479 upload was 54,489 bytes. OCR and CLIP ran on that upload. The model received a 512 × 225 image of 19,008 bytes and one caption. In the cold run, OCR took 0.349 s, CLIP took 0.660 s, the Qdrant vector lookup took under 0.001 s, and payload preparation took 0.006 s. The explicit figure path used no cross-encoder reranking. Ollama spent 4.368 s loading, 38.977 s processing the prompt and image, and 0.731 s generating seven output tokens. Validation took under 0.001 s.

In a prior implementation replay on this host, two structured responses failed application citation validation. It returned the fallback caption after 108.030 s. In the release profile, one request returned a usable source index on both attempts. The identical warm app payload also passed in a direct Ollama replay at 1.122 s. Residency and reuse of the same prompt and image both affect that warm measurement. Cold photo latency exceeded 30 seconds. Timings cover one confirmed image and its repeat, with no general VLM latency claim. [Prior replay](evaluation-data/results/release-photo-before-v2.json) · [Photo stages and direct replay](evaluation-data/results/release-photo-v2.json)

The separate OCR, MCP and Ollama failure tests exercise the visible recovery paths. The photo failure test injects an unavailable model and requires the manual caption and a French fallback notice. It also supplies the wrong figure and requires clarification without an asserted claim.

### Reproducing the release measurements

Use the clean setup from the README, stop any app holding the evaluation index, and use its own data directory without an account override.

```powershell
$env:OLLAMA_TEXT_MODEL = 'qwen2.5:0.5b'
$env:OLLAMA_NUM_CTX = '2048'
$env:OLLAMA_VISION_NUM_CTX = '4096'
$env:MAINTIDOC_LOW_MEMORY = '1'
$env:OMP_THREAD_LIMIT = '1'
$env:OLLAMA_KEEP_ALIVE = '2m'
& $python -m maintidoc.demo --photo-profile --output .maintidoc/photo-profile.json
$env:OLLAMA_KEEP_ALIVE = '0'
& $python -m maintidoc.demo --output .maintidoc/release-live-v2.json
foreach ($case in 2,5,11) {
    & $python -m maintidoc.demo --simple-profile $case --output ".maintidoc/simple-$case.json"
}
```

Before a cold photo run, check `ollama ps` for an unloaded vision model. The photo profile records the actual model residency. The historical 12-case driver and narrow rubric stay available for comparison.

### Local MLflow

`python -m maintidoc.track evaluation-data/results/release-live-v2.json` exited 0 and published the fresh evaluation into the isolated local file store. The run detail page showed the answer counts, retrieval metrics and timing metrics. The `evaluation/release-live-v2.json` artifact is byte-identical to the tracked report and contains all 12 cases. The Windows viewer needed `graphql-core==3.2.6` with MLflow 3.18.0 to render the run status enum.

```powershell
$env:MLFLOW_ALLOW_FILE_STORE = 'true'
$store = Join-Path $validation 'mlruns'
$env:MLFLOW_TRACKING_URI = ([System.Uri]$store).AbsoluteUri
& $python -m maintidoc.track evaluation-data/results/release-live-v2.json
python -m mlflow ui --backend-store-uri $store --host 127.0.0.1 --port 5002 '--waitress-opts=--threads=2'
```

Run `97efc75dfbf74e3c9275573f524ff2d7`. [Local run](http://127.0.0.1:5002/#/experiments/668661021435832281/runs/97efc75dfbf74e3c9275573f524ff2d7?workflowType=machine_learning) · [Run verification](evaluation-data/results/release-mlflow-v2.json)

### Coursework coverage

| Brief item | Release scope and dependency |
| --- | --- |
| Native prototype | One authorized fictional manual, a scoped synthetic revision fixture, French text and photo input, citations, MCP history, and exact ticket approval backed by SQLite. |
| 30–50 documents and two equipment families | Pending approved document set or confirmation to author a second synthetic family. SAN-DEMO-002 tests access and versioning within the same fictional family. |
| Approximately 150 scenarios and the larger adaptation exercise | Pending scope confirmation and representative material. The release uses the 12 printed questions, 20 versioned scenario entries plus two path-loss phrasings, and separate browser and integration checks. The existing experimental head used eight pairs. A coursework-scale run calls for 800–1,500 verified examples and splits by document or family. |
| FastAPI, PostgreSQL and MinIO | Pending confirmation that the proposed architecture is required. The release uses Streamlit, LangGraph, Qdrant, file snapshots and SQLite over MCP. |
| Deployment and budgets | Compose configuration checked. A working Docker engine is required for build and container acceptance. Cross-user quotas, GPU ceilings and global 60-second processing enforcement need a confirmed deployment target and validation. |
| External maintenance service | The reproducible prototype uses simulated maintenance. A real integration would require an approved sandbox and connection details. |

There is no approved exclusion recorded for the larger brief items. Coursework completion depends on confirming the required breadth and validating it.

### Release acceptance ledger

| Check and command or workflow | Environment and expected result | Observed result and evidence |
| --- | --- | --- |
| `python --version`, `python -m venv`, `python -m pip install -r requirements.txt`, then `python -m pip check` | Fresh Python 3.13 environment with system-site packages disabled. Core dependency resolution succeeds. | **Passed.** Python 3.13.14. Install and both dependency checks exited 0, including after separate Playwright and MLflow extras. [Environment](evaluation-data/results/release-environment.json) |
| `python -m maintidoc.access`, `python -m maintidoc.retrieval`, `python -m maintidoc.health --account reader`, `python -m streamlit run app.py --server.port=8503` | Fresh local account file and embedded data. Index, OCR, MCP and Ollama readiness plus web health. | **Passed.** Provisioning, indexing and readiness exited 0. Streamlit health returned HTTP 200. The fresh app rendered AL-01 and the full path-loss procedure. [Native browser](evaluation-data/results/release-web-v2.json) |
| Reindex isolated legacy copy, then request `--revision 9.9` and rerun readiness | Version-1 manifest and real local encoders. Block stale extraction, publish version 3 and preserve the active generation on failure. | **Passed.** Legacy readiness exited 1, successful reindex exited 0, invalid revision exited 1, and post-failure readiness exited 0. [Migration](evaluation-data/results/release-migration-v2.json) |
| `python -m unittest discover -s tests -v` with `MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:16334` | Isolated Windows Qdrant 1.20.0, matching client, real embedded Qdrant and MCP, deterministic model and encoder doubles where declared. | **Passed.** 17 tests, exit 0. Covered role recheck at write time, stale approval, refusal, exact content, concurrent retry, restart, scoped document previews and ticket evidence, shared-index concurrent updates, and failed publication. |
| `python preview.py --index` | Separate preview data and cached MiniLM. Locate the source row. | **Passed.** Exit 0, AL-01 on page 5 with extraction version 3. |
| Chrome browser rehearsal and follow-up source preview | Fresh scoped reader and technician accounts, real Ollama, inherited ticket store empty. Show cited alarm and procedure, correct upload and ambiguity, reader denial, refusal and exact creation. | **Passed.** Chrome showed all seven main checks and the scoped revision 1.0 figure. The original combined revision check stopped at a collapsed preview. The corrected follow-up opened the preview and verified its marker and revision. [Browser evidence](evaluation-data/results/release-web-v2.json) |
| Chrome `--persisted-only --revision 2.0 --prior-evidence` after indexing the revised fixture and restarting the app | Same SQLite store, scoped accounts and active registry. Read the identical approved ticket and new fixture revision. | **Passed.** Readiness exited 0 and Streamlit health returned HTTP 200. The visible ticket identifier and description had the same fingerprint before and after restart. Chrome exposed the new fixture marker and revision 2.0. [Restart evidence](evaluation-data/results/release-web-restart-v2.json) |
| `python -m maintidoc.demo` and PDF review | Same 12 cases and fixed retrieval labels. Complete supported answers with manual evidence. | **Passed.** Exit 0, 11/12 under v1 and 12/12 under v2, 17/17 reviewed citations. Recall@5 1.000, nDCG@5 0.933, MRR@10 0.903. [Run](evaluation-data/results/release-live-v2.json) · [Review](evaluation-data/results/release-citation-review.json) |
| Photo model, ambiguity and fault injection | Real CPU vision request plus separate deterministic model failure. Single-image response within Ollama timeout, cited fallback on failure. | **Passed.** Chrome confirmed a real model match in 40.817 s server wall time. The three degraded crops ranked their matching figures first and the unrelated photo prompted clarification. Independent automated fault injection verified the French fallback notice and caption. Automatic command review blocked launching an additional browser instance with the model URL deliberately unavailable. [Photo profile](evaluation-data/results/release-photo-v2.json) |
| `python -m maintidoc.demo --simple-profile` for 2, 5 and 11 | One new Windows process per case and immediate repeats. Target p95 below 30 s for these simple lookups. | **Passed.** Three cold p95 0.016 s, three warm p95 0.009 s, zero timeouts. Cold confirmed-photo latency was 45.398 s on CPU. [Simple profile](evaluation-data/results/release-simple-v2.json) |
| `docker compose config --quiet` and `docker version` | Isolated Compose configuration and reachable engine. | **Passed** configuration, exit 0. **Blocked** container execution. Docker Desktop Linux engine pipe was unavailable. Clean build, host Ollama calls from the app container, acceptance and restart still need a working engine. |
| Telegram `reply` adapter tests and private live workflow | Reader-only private allowlist, cited answer, refusal and handling of a service error. | **Passed** local tests. **Blocked** live validation. An authorized bot token, approved private chat allowlist and corresponding reader account are needed to repeat the three checks through Telegram. |
| `python -m maintidoc.track` and browser inspection | Local MLflow with a version-compatible viewer. Finished run, metrics and unchanged per-case artifact. | **Passed.** Export and inspection exited 0. [Run and artifact check](evaluation-data/results/release-mlflow-v2.json) |

The native prototype is ready for the supplied fictional manual and simulated maintenance demonstration. Complete coursework remains pending confirmation of the broader corpus, held-out evaluation and training, deployment architecture, and resource budget requirements.
