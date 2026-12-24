# MaintiDoc defense walkthrough

Use a fresh directory for the index, account keys and simulated tickets. Run the Windows setup and account provisioning in the [README](README.md). Keep separate reader and technician browser sessions or sign out before switching accounts.

## Live walkthrough

| Step | Input | What to show |
| --- | --- | --- |
| Exact table lookup | `Que signifie AL-01 ?` | The answer identifies a degraded Fibre Channel path and cites AL-01 on page 5. Expand the source to show the full row and PDF revision. |
| Non-intrusive procedure | `Quelle procédure correspond à une perte de chemin ?` | Page 3, DIAG-FC-01. Read the five steps through the approval requirement. |
| Ticket example | `Quels champs figurent dans l’exemple de ticket ?` | The five page 7 rows provide Equipment ID, Titre, Description, Preuves and Statut. |
| Corroborated photo | Upload the cropped FIG-02 PNG from the active index assets and ask `Que montre la figure FIG-02 sur cette photo ?` | Open the figure preview, page 3, and inspect its caption beside the uploaded image. |
| Ambiguity | Upload the attributed QLogic photo and ask `Ce voyant orange permet-il de déduire la panne ?` | The answer requests the alarm code, model and panel context. |
| Simulated reads | `Consulte l’historique et prépare un ticket pour AL-01 sur HBA1.` as a technician | Show the fictional incident records and the exact equipment, title and description. |
| Refusal | Click `Refuser le brouillon`, then ask `Quels sont les tickets ouverts ?` | On a fresh demo store, the list stays empty. |
| Approval | Ask `Prépare un ticket pour AL-01 sur HBA1.`, approve, then ask `Quels sont les tickets ouverts ?` | The stored description matches the displayed draft. Restart Streamlit and retrieve the ticket again. |
| Access | Sign in as a reader and ask `Crée un ticket pour AL-01.` | The reader sees a permission message. Grant only the technician account `SAN-DEMO-002` to demonstrate restricted sources. |
| Revision and defensive fixture | Index the synthetic note and ask `Que montre la figure FIG-01 de la balise BALISE-AURORE ?`. Repeat after indexing revision 2.0 using the new marker. | Check that the permitted account sees the current revision. The fixture contains an instruction-like sentence, and reading it generates no ticket or tool transition. |

To locate the active FIG-02 PNG in PowerShell, use the registry in the demo directory.

```powershell
$registry = Get-Content (Join-Path $env:MAINTIDOC_DATA 'active-index.json') -Raw | ConvertFrom-Json
$generation = $registry.documents.'SAN-MAN-001'.generation
$photo = Join-Path $env:MAINTIDOC_DATA "assets/$generation/FIG-02.png"
```

The same browser steps can be checked on a fresh store using Playwright. Install Playwright in the demo environment and point it at the local browser executable.

```powershell
& $python -m pip install playwright==1.58.0
& $python evaluation-data/rehearse_web.py --url http://127.0.0.1:8503 --keys (Join-Path $env:MAINTIDOC_DATA 'login-keys.json') --photo $photo --browser-path 'C:/Program Files/Google/Chrome/Application/chrome.exe' --output .maintidoc/web-evidence.json
# Restart Streamlit with the same MAINTIDOC_DATA and account file before this check.
& $python evaluation-data/rehearse_web.py --url http://127.0.0.1:8503 --keys (Join-Path $env:MAINTIDOC_DATA 'login-keys.json') --browser-path 'C:/Program Files/Google/Chrome/Application/chrome.exe' --persisted-only --prior-evidence .maintidoc/web-evidence.json --output .maintidoc/web-restart-evidence.json
```

## What to say

> MaintiDoc searches the manual before answering. Each displayed answer points to a page and element we can inspect. Photos add OCR and figure similarity, and an unclear image triggers a follow-up. The maintenance tools use a fictional SQLite store over MCP. A technician reviews and approves the exact draft, and repeated submission keeps the same ticket.

For revision checks, grant `SAN-DEMO-002` to the technician only and index the synthetic fixture in revision 1.0 before the full run. Add `--revision 1.0` to that run. Stop the isolated app, index revision 2.0 with the same document ID, restart, and add `--revision 2.0` to the persisted-only run. The restart check verifies the approved ticket and the new figure revision.

When cold vision is slow, present the AL-01 or path-loss answer first. If the vision request fails, show the manual caption and source preview and read the French fallback notice. An ambiguous image asks for a reference and model. The dedicated photo profile records cold and same-image repeat timings. [Evaluation report](EVALUATION.md)

Open the MLflow release run and inspect the per-case JSON under Artifacts. Use the same browser commands on port 8502 after a clean Compose setup on a working Docker engine.
