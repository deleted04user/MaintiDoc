# Finish MaintiDoc and prepare the submission

You are the coding agent responsible for completing and validating MaintiDoc in `C:/Users/oussa/OneDrive/Desktop/RAGOMAR`. Implement the remaining work, run the available acceptance tests, and prepare a reproducible submission. Continue with independent work whenever a dependency is blocked. Use English for the code handoff and evaluation report. Preserve the French interface, French answers, and the existing Streamlit design.

MaintiDoc serves the fictional SAN-LAB 2000 simulator. Preserve the working stack and behavior: Streamlit, LangGraph, embedded or shared Qdrant, dense and lexical search, CLIP, Tesseract, the base BGE reranker, Ollama, and simulated maintenance over MCP stdio with SQLite. Keep the existing document and element IDs, persisted formats where compatible, role boundaries, and exact-draft approval behavior. Treat the manual and fixtures as fictional maintenance data.

## 1. Take over the current checkout

1. Read the applicable `AGENTS.md`, `README.md`, `EVALUATION.md`, `DEMO.md`, `evaluation-data/scenarios-v1.json`, the saved per-case reports, and the project brief in `data/`. Inspect `git status --short --branch`, the diff, and untracked evaluation artifacts. The last audit found `main` at `4441c9f` with substantial uncommitted implementation and evidence. Preserve that work and check the current state before editing.
2. Use the checked-in reports as the before snapshot. The native browser demo, role checks, path-loss procedure, figure preview, clarification, exact ticket approval and restart persistence passed. A fresh audit passed 15 native tests and separately passed the shared-Qdrant test. The live native app and local MLflow returned HTTP 200. The tested shared configuration emitted a version warning for client 1.20.0 with server 1.18.3.
3. Keep an acceptance ledger with the command or workflow, environment, expected result, observed result, and evidence location. Record results as passed, failed, or blocked. Distinguish deterministic tests, real-model runs, browser checks, and service checks. Preserve the historical reports and put fresh evidence in new files or a clearly versioned section.
4. Use isolated runtime directories for tests, indexing and demo accounts. Keep credentials, raw uploads, runtime databases, caches, temporary browser data, and model weights in ignored storage. Keep relevant synthetic fixtures and sanitized evaluation artifacts in the repository. Before using shared services, identify their owner and current state.

## 2. Verify a clean native install and default startup

The declared requirements resolved for Python 3.13 during the audit. The existing virtual environment inherits system packages, and `pip check` reported Streamlit conflicts involving Pillow and Starlette. The verified demo used a rebuilt isolated index. The default data directory still contained a legacy index.

1. Create a clean Python 3.13 environment without inherited packages. Install project requirements and any requested evaluation extras separately. Run `python -m pip check` in that environment. If project dependencies genuinely conflict, resolve the conflict in the dependency declarations and repeat the clean install. Record the Python version, package versions, OCR languages, model names and digests, index version, and exact setup commands.
2. Verify first startup with an empty data directory and fresh simulated accounts. Use the documented `python -m maintidoc.retrieval`, `python -m maintidoc.health`, and `python -m streamlit run app.py` entry points. Confirm that a newly indexed `SAN-MAN-001` returns AL-01 and all five path-loss steps from DIAG-FC-01 on page 3.
3. Rehearse the documented reindex or migration procedure on an isolated copy of a legacy index. Check compatibility messages, the published revision and extraction version, and preservation of the last working publication after a failed reindex. Verify that a restart uses the migrated data and that the setup guide directs a fresh user to the current index.
4. Run the full regression suite, the native browser rehearsal, and its `--persisted-only` check after restarting the app. Repeat the shared-Qdrant test with an isolated compatible server if available. Report the actual coverage of each run. If migrating an existing installation requires stopping a service or altering a live data directory, preserve its data and obtain any required authorization before that operation.

Start from the repository root in a shell without inherited MaintiDoc account or Qdrant overrides. Prepare Tesseract and Ollama as documented in `README.md`. Use an interpreter that reports Python 3.13 and a fresh validation directory for each install rehearsal. Run the commands in order and resolve any error before continuing.

```powershell
python --version
$validation = Join-Path (Get-Location).Path (Join-Path '.maintidoc' ('release-check-' + (Get-Date -Format 'yyyyMMdd-HHmmss')))
python -m venv (Join-Path $validation '.venv')
$python = Join-Path $validation '.venv/Scripts/python.exe'
$env:MAINTIDOC_DATA = Join-Path $validation 'data'
& $python -m pip install -r requirements.txt
& $python -m pip check
& $python -m unittest discover -s tests -v
& $python -m maintidoc.access
$env:MAINTIDOC_ACCOUNTS = Join-Path $env:MAINTIDOC_DATA 'accounts.json'
& $python -m maintidoc.retrieval
& $python -m maintidoc.health --account reader
& $python -m streamlit run app.py --server.port=8503
```

Use the isolated accounts and asset paths in the browser rehearsal documented in `DEMO.md`. Adjust the demo URL to the validation port, and run offline evaluations in a separate data directory or after releasing the embedded index lock.

## 3. Fix and remeasure answer quality

The saved real-model baseline recorded 4/12 complete answers with expected citations. The current final report recorded 7/12. On the fixed historical retrieval labels, Recall@5, nDCG@5 and MRR@10 moved from 0.917/0.850/0.819 to 1.000/0.933/0.903. The new work should improve answers and citations while preserving the retrieval gains.

| Case | What to verify in the PDF and current pipeline | Passing answer |
| --- | --- | --- |
| Q01, role of the two fabrics | The page 2 excerpt labeled P2-2 states the expected fabric fact. The grading rubric rejected the cited element. Review the exact source and the requirement for complementary figure evidence. | The answer states the role correctly and cites evidence that supports it. If the answer rubric omitted a valid source, document the correction and apply the revised rubric equally to before and after outputs. |
| Q02, zoning | Check the glossary row and the labeled FIG-02 diagram. Keep the published historical retrieval labels for the original comparison. | Explain that zoning controls port visibility within a fabric, with source evidence useful for inspecting where it applies. |
| Q07, checks before preparing a ticket | Trace the retrieved PROC-SAN-01 passage through context selection and answer generation. | Include date/time, the affected scope, and the evidence, limits and hypotheses to record, with the procedure citation. |
| Q11, capacity alert | The current top results already contain AL-04. Trace why the workflow requests clarification instead of using the alarm row. | Identify AL-04 as low free capacity, with its manual-row citation and any response guidance supported by that row. |
| Q12, example ticket fields | Inspect the example ticket table and the missing fields in the report. The recorded answer quoted a heading and an orange-LED paragraph. | Return the five actual fields and cite the corresponding example table. Use the relevant rows together so the answer is complete. |

1. Trace failures through extraction, candidate retrieval, context selection, generation, citation validation and fallback. Implement the earliest applicable fix. Use general document structure and relevance checks, such as keeping related table rows together or handling well-supported exact alarm and procedure lookups. Keep evaluation question wording out of production routing rules.
2. Add regressions for the specific defects found. Test French paraphrases, source selection when several rows support one answer, an irrelevant excerpt carrying a valid element ID, and cases that genuinely require clarification. Check that rejected citation claims cannot reappear as unrelated fallback text. Preserve AL-01, the five-step path-loss answer, document permissions, and the maintenance flows.
3. Run the same twelve real-model questions and keep the versioned scenarios. Keep the original retrieval labels and metrics available for comparison. Document any answer-rubric revisions, separately report both rubric versions when useful, and distinguish complete answers, citation support, useful abstentions, and retrieval metrics.
4. Manually review cited facts in the sampled answers against the PDF. Calculate supported citations as a fraction of reviewed citations, with the denominator, abstention cases and rubric recorded. Compare the measured result with the brief's proposed 90% citation-support target. Include limitations when the sample is too small for a wider claim. Use the base reranker unless a representative held-out comparison demonstrates a better result. Keep evaluation questions and close paraphrases out of tuning.

## 4. Complete the photo model flow and measure latency

The confirmed FIG-02 photo retrieved the right figure, and CLIP ranked all three degraded figure crops first for their respective queries. Ambiguous and unrelated photos prompted clarification. A direct one-image Ollama probe returned a structured claim. The full workflow first exceeded its 2,048-token vision context, then reached a 60-second model timeout after moving to one image and a separate 4,096-token vision context. The app returned a page 3 figure caption through the fallback. The full twelve-question run measured median 49.865 seconds and p95 89.170 seconds. The brief proposes p95 below 30 seconds for simple requests.

1. Reproduce the confirmed-reference photo flow through the app and isolate wall time for OCR, CLIP/Qdrant, reranking, candidate assembly, model loading, inference, citation validation and fallback. Record cold and warm runs, the device, memory/model configuration, the number of model calls, and output validation. Compare a direct successful model request with the actual app payload and timings.
2. Make a measured improvement that fits the declared target hardware. Examine image dimensions, context size, number and length of excerpts, inference limits, model residency, repeated loads, and deterministic answers for well-supported lookups. Preserve useful image detail, grounding and authorization. Prefer settings with measured impact. Record any model or hardware change and rerun comparable cases.
3. Verify that the normal confirmed-photo flow receives a usable real model response within its operating timeout, and that the displayed claim is supported by the permitted figure or text. Independently verify that a model failure uses a clear fallback or clarification. Preserve the separate rule that image similarity alone is insufficient for diagnosis.
4. Measure the simple-query subset separately from the full twelve cases and the photo flows. Define the subset before measurement. Report sample size, median, p95, timeout rate and cold versus warm settings. Use the brief's 30-second p95 target for the named simple-query profile. If the available host misses it, report the observed gap and the configuration actually tested. An increased timeout can support recovery and supplies no evidence of a speedup.

## 5. Validate Docker and the secondary client

1. Recheck Docker reachability and run `docker compose config --quiet`. Previous attempts found the Docker Desktop Linux engine pipe unavailable. Protect existing Docker workloads and volumes. Use an available authorized host for container validation, and avoid disrupting a shared engine to run this project.
2. On a working Docker host, use an isolated Compose project and fresh named volumes. Verify the clean build, locally mounted accounts secret, host Ollama reachability from the app container, document indexing, application/dependency readiness, and browser on the documented port. Run the native acceptance scenarios through the container. Restart it and verify the current index, role behavior and stored ticket survive. Record exact commands, host/container dependencies, health results and sanitized logs.
3. Keep Telegram text-only, loopback or shared-Qdrant arrangements consistent with the README, and the bot limited to approved private chats with reader permissions. Rerun the local adapter tests. With an authorized bot token, allowlist and account, privately verify a cited answer, refusal to create a ticket, and graceful handling of a service error. Use environment or secret configuration for the token. If live access is unavailable, report the precise missing prerequisite and the local checks that passed.
4. Rerun the maintenance and access acceptance cases on each runtime under test. Verify an unchanged persisted ticket after duplicate submission or retry and after restart, no ticket on refusal, a stale draft requiring the documented recovery, role recheck at write time, and restricted evidence staying outside reader context, source previews and open-ticket output.
5. Export the fresh run through `maintidoc.track` to local MLflow. Open the run and inspect its metrics and per-case artifact. Record the run ID and usable viewer command. Preserve the separation between historical, deterministic and real-model evidence.

## 6. Confirm the coursework scope

The current corpus is the supplied fictional manual and a synthetic fixture that exercises scopes and revisions. The original brief describes a larger corpus of 30–50 authorized documents across two equipment families, approximately 150 evaluation scenarios, a larger reranker training exercise, and a possible deployment architecture with a separate FastAPI service and distinct storage components.

1. Identify which of those items are required for the submission being prepared. If the approved scope includes the larger evaluation, build a versioned case set with provenance, expected facts and references, observable negative cases and permission boundaries. Report coverage by equipment family and scenario type. Use approved, licensed or explicitly synthetic material and keep source attribution. Keep training data separate from held-out evaluation, and report the actual dataset and exact comparison if a reranker training exercise is required.
2. Where a larger corpus, second approved equipment family, separate service or operational resource limits are required, implement and verify the confirmed scope with the same document access and ticket approval rules. Keep the simulated maintenance backend for the reproducible coursework demo. Integrate an external maintenance system only with an approved sandbox and required connection details.
3. If requirements or approved material are missing, finish the other phases and identify the exact dependency or scope decision. Explicitly list larger brief items as completed, approved scope exclusions, or pending confirmation. Use observed results and actual sample sizes in the submission.

## 7. Deliver a release someone else can reproduce

1. Update `README.md`, `DEMO.md` and `EVALUATION.md` with the verified clean setup, model settings, upgrade instructions, browser walkthrough, Docker and Telegram evidence, MLflow location, before/after tables, and known limits. List exact commands and exit outcomes. Preserve the French demo questions and the fictional-data explanation.
2. Rehearse the final demo from the release candidate with isolated accounts and data. Verify alarm and procedure citations, matching and ambiguous photos, reader denial, exact technician preview, refusal, approval, retry, persistence, and revision update. Cross-check that the report describes the same code, corpus, settings and evidence. Include a short fallback demo path for a slow or unavailable vision model.
3. Run the final test suite, Compose configuration check, and `git diff --check`. Review all intended source, docs and evaluation artifacts. Verify repository hygiene for credentials, raw uploads, runtime databases, caches, and model weights. Make the local submission commit after verifying it is safe to include the working-tree changes and artifacts. Report the commit and working-tree status. Publish only if the user has authorized the destination and action.
4. End with a sign-off table covering clean native install, automated tests, browser flows, answer/citation metrics, visual model and fallback, latency, Docker, Telegram, MLflow and release. Each row needs a result and evidence. For any remaining blocker, name the missing dependency, practical impact and the exact validation still required. Give separate verdicts for a native prototype submission and for the complete confirmed coursework scope.
