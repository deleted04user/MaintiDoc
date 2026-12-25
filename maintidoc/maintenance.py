import asyncio
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import pymupdf
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from .corpus import CLIMATE_EQUIPMENT, DATA, DOCUMENT, EQUIPMENT, EQUIPMENT_DOCUMENTS, MANUAL, ROOT
from .permissions import permissions
from .processing import remaining

server = FastMCP("MaintiDoc — maintenance de démonstration", log_level="WARNING")
APPROVAL_SECONDS = 900
CLIMATE_HISTORY = (
    ("CLIM-INC-01", "2026-10-06", "Capteur Azur", "Ecart de lecture fictif consigne pour revue."),
    ("CLIM-INC-02", "2026-10-22", "Journal Nacre", "Horodatage controle sur un enregistrement fictif."),
)


class HistoryResult(TypedDict):
    equipment_id: str
    history: list[dict[str, str]]


class OpenTicketsResult(TypedDict):
    equipment_id: str
    tickets: list[dict[str, str]]


class TicketResult(TypedDict):
    ticket_id: str
    created_at: str
    already_created: bool


def check_equipment(equipment_id):
    if equipment_id not in EQUIPMENT_DOCUMENTS:
        raise ValueError("Équipement inconnu dans le corpus de démonstration.")


def connect(root=None):
    root = root or Path(os.environ.get("MAINTIDOC_DATA", str(DATA)))
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "maintenance.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                request_id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL,
                title TEXT NOT NULL, description TEXT NOT NULL, actor TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS ticket_approvals (
                request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, draft_hash TEXT NOT NULL,
                instance TEXT NOT NULL, expiry INTEGER NOT NULL, decision TEXT NOT NULL,
                documents TEXT NOT NULL DEFAULT '["SAN-MAN-001"]'
            )
        """)
        if "documents" not in {row["name"] for row in db.execute("PRAGMA table_info(ticket_approvals)")}:
            db.execute("""ALTER TABLE ticket_approvals ADD COLUMN documents
                          TEXT NOT NULL DEFAULT '["SAN-MAN-001"]'""")
        db.execute("""
            CREATE TABLE IF NOT EXISTS write_audit (
                actor TEXT NOT NULL, request_id TEXT NOT NULL,
                outcome TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
    return db


def audit(db, actor, request_id, outcome):
    db.execute("INSERT INTO write_audit (actor, request_id, outcome) VALUES (?, ?, ?)",
               (actor, request_id, outcome))


def peer():
    actor = os.getenv("MAINTIDOC_ACTOR")
    role = os.getenv("MAINTIDOC_ROLE")
    if not actor or role not in ("reader", "technician"):
        raise PermissionError("Identité MCP requise.")
    return actor, permissions(actor, role)


@server.tool()
def get_equipment_history(equipment_id: str) -> HistoryResult:
    """Read the fictional interventions for the requested equipment family."""
    check_equipment(equipment_id)
    if EQUIPMENT_DOCUMENTS[equipment_id] not in peer()[1][1]:
        raise PermissionError("Historique inaccessible.")
    if equipment_id == CLIMATE_EQUIPMENT:
        return {"equipment_id": equipment_id, "history": [
            dict(incident=incident, date=date, asset=asset, observation=observation)
            for incident, date, asset, observation in CLIMATE_HISTORY]}
    with pymupdf.open(MANUAL) as doc:
        rows = []
        for block in doc[6].get_text("blocks", sort=True):
            if block[4].startswith("INC-"):
                incident, date, asset, observation = block[4].strip().splitlines()
                rows.append(dict(incident=incident, date=date, asset=asset, observation=observation))
    return {"equipment_id": equipment_id, "history": rows}


@server.tool()
def get_open_tickets(equipment_id: str) -> OpenTicketsResult:
    """Read approved tickets in the local demo store."""
    check_equipment(equipment_id)
    _, (_, documents) = peer()
    if equipment_id == CLIMATE_EQUIPMENT and EQUIPMENT_DOCUMENTS[equipment_id] not in documents:
        raise PermissionError("Tickets inaccessibles.")
    db = connect()
    try:
        rows = db.execute("""
            SELECT t.request_id AS ticket_id, t.title, t.description, t.created_at
            FROM tickets t LEFT JOIN ticket_approvals a ON a.request_id = t.request_id
            WHERE t.equipment_id = ? AND NOT EXISTS (
                SELECT 1 FROM json_each(COALESCE(a.documents, ?)) required
                WHERE required.value NOT IN (SELECT value FROM json_each(?))
            )
            ORDER BY t.created_at DESC, t.rowid DESC LIMIT 20
        """, (equipment_id, json.dumps([EQUIPMENT_DOCUMENTS[equipment_id]]), json.dumps(sorted(documents))))
        return {"equipment_id": equipment_id, "tickets": [dict(row) for row in rows]}
    finally:
        db.close()


def sign(secret, actor, request_id, expiry, equipment_id, title, description):
    payload = json.dumps([actor, request_id, expiry, equipment_id, title, description],
                         ensure_ascii=False, separators=(",", ":"))
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def draft_hash(request_id, equipment_id, title, description):
    check_equipment(equipment_id)
    if not (re.fullmatch(r"[0-9a-f]{32}", request_id) and 1 <= len(title.strip()) <= 150
            and 1 <= len(description.strip()) <= 3500 and len(title) <= 150 and len(description) <= 3500):
        raise ValueError("Brouillon invalide.")
    content = json.dumps([equipment_id, title, description], ensure_ascii=False)
    return hashlib.sha256(content.encode()).hexdigest()


@server.tool()
def create_ticket(equipment_id: str, title: str, description: str, approval_token: str) -> TicketResult:
    """Create one ticket from an approval for the exact content."""
    actor, (role, documents) = peer()
    if role != "technician":
        raise PermissionError("Création réservée aux techniciens.")
    secret = os.environ.get("MAINTIDOC_APPROVAL_SECRET", "")
    match = re.fullmatch(r"([0-9a-f]{32})\.(\d{1,12})\.([0-9a-f]{64})", approval_token)
    if not secret or not match:
        raise ValueError("Approbation requise ou contenu invalide.")
    request_id, expiry, digest = match.groups()
    fingerprint = draft_hash(request_id, equipment_id, title, description)
    expected = sign(secret, actor, request_id, expiry, equipment_id, title, description)
    if int(expiry) < time.time() or not hmac.compare_digest(digest, expected):
        raise ValueError("Approbation invalide, expirée ou différente du brouillon.")
    db = connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            approval = db.execute("SELECT * FROM ticket_approvals WHERE request_id = ?",
                                  (request_id,)).fetchone()
            if (not approval or approval["actor"] != actor or approval["draft_hash"] != fingerprint
                    or approval["decision"] != "approved" or not set(json.loads(approval["documents"])) <= documents):
                raise PermissionError("Approbation requise pour ce brouillon.")
            if approval["expiry"] < time.time() and not db.execute(
                    "SELECT 1 FROM tickets WHERE request_id = ?", (request_id,)).fetchone():
                raise PermissionError("Approbation expirée.")
            inserted = db.execute("""INSERT INTO tickets (request_id, equipment_id, title, description, actor)
                                     VALUES (?, ?, ?, ?, ?) ON CONFLICT(request_id) DO NOTHING""",
                                  (request_id, equipment_id, title, description, actor))
            record = db.execute("SELECT * FROM tickets WHERE request_id = ?", (request_id,)).fetchone()
            if tuple(record[field] for field in ("equipment_id", "title", "description", "actor")) != (
                    equipment_id, title, description, actor):
                raise ValueError("Cet identifiant est déjà lié à un autre ticket.")
            audit(db, actor, request_id, "created" if inserted.rowcount else "replayed")
            return {"ticket_id": request_id, "created_at": record["created_at"],
                    "already_created": inserted.rowcount == 0}
    finally:
        db.close()


class Maintenance:
    def __init__(self, root=DATA):
        self.root = root
        self.secret = uuid4().hex + uuid4().hex
        self.instance = uuid4().hex

    async def _call(self, actor, calls, role="technician"):
        role = permissions(actor, role)[0]
        accounts = os.getenv("MAINTIDOC_ACCOUNTS")
        env = {"MAINTIDOC_DATA": str(self.root), "MAINTIDOC_ACTOR": actor,
               "MAINTIDOC_APPROVAL_SECRET": self.secret, "MAINTIDOC_ROLE": role}
        if accounts:
            env["MAINTIDOC_ACCOUNTS"] = str(Path(accounts).resolve())
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "maintidoc.maintenance"], cwd=str(ROOT),
            env=env,
        )
        async with asyncio.timeout(remaining(55)):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
                    await session.initialize()
                    outputs = {}
                    for tool, args in calls:
                        result = await session.call_tool(tool, args)
                        if result.isError or result.structuredContent is None:
                            raise RuntimeError(f"Appel MCP refusé ou indisponible ({tool}).")
                        outputs[tool] = result.structuredContent
                    return outputs

    def read(self, equipment_id, actor, tools, *, role="technician"):
        check_equipment(equipment_id)
        if not set(tools) <= {"get_equipment_history", "get_open_tickets"}:
            raise ValueError("Outil de lecture inconnu.")
        return asyncio.run(self._call(actor, [(tool, {"equipment_id": equipment_id})
                                              for tool in dict.fromkeys(tools)], role))

    def stage(self, actor, request_id, draft, *, documents=(DOCUMENT,)):
        role, allowed = permissions(actor)
        if draft["equipment_id"] == CLIMATE_EQUIPMENT:
            documents = set(documents) | {EQUIPMENT_DOCUMENTS[CLIMATE_EQUIPMENT]}
        if role != "technician" or not set(documents) <= allowed:
            raise PermissionError("Brouillons réservés aux techniciens.")
        fingerprint = draft_hash(request_id, **draft)
        with closing(connect(self.root)) as db, db:
            db.execute("""INSERT INTO ticket_approvals
                          (request_id, actor, draft_hash, instance, expiry, decision, documents)
                          VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
                       (request_id, actor, fingerprint, self.instance, int(time.time()) + APPROVAL_SECONDS,
                        json.dumps(sorted(documents))))
            audit(db, actor, request_id, "staged")

    def decide(self, actor, request_id, draft, accepted):
        role, documents = permissions(actor)
        if role != "technician":
            raise PermissionError("Approbation réservée aux techniciens.")
        fingerprint = draft_hash(request_id, **draft)
        outcome = "approved" if accepted is True else "refused"
        with closing(connect(self.root)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            record = db.execute("SELECT * FROM ticket_approvals WHERE request_id = ?", (request_id,)).fetchone()
            if (not record or record["actor"] != actor or record["instance"] != self.instance
                    or record["draft_hash"] != fingerprint or record["expiry"] < time.time()
                    or not set(json.loads(record["documents"])) <= documents
                    or record["decision"] not in {"pending", outcome}):
                raise PermissionError("Brouillon modifié, expiré ou issu d’une autre session.")
            if record["decision"] == "pending":
                db.execute("UPDATE ticket_approvals SET decision = ?, expiry = ? WHERE request_id = ?",
                           (outcome, int(time.time()) + APPROVAL_SECONDS, request_id))
                audit(db, actor, request_id, outcome)

    def create(self, actor, request_id, draft):
        if permissions(actor)[0] != "technician":
            raise PermissionError("Création réservée aux techniciens.")
        draft_hash(request_id, **draft)
        expiry = str(int(time.time()) + 120)
        digest = sign(self.secret, actor, request_id, expiry,
                      draft["equipment_id"], draft["title"], draft["description"])
        args = {**draft, "approval_token": f"{request_id}.{expiry}.{digest}"}
        return asyncio.run(self._call(actor, [("create_ticket", args)]))["create_ticket"]


if __name__ == "__main__":
    server.run(transport="stdio")
