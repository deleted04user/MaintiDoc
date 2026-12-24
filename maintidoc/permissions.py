"""Access policy shared by Streamlit, Telegram, and the maintenance service."""
import json
import os

from .corpus import DOCUMENT


def accounts():
    filename = os.getenv("MAINTIDOC_ACCOUNTS")
    if not filename:
        return None
    try:
        with open(filename, encoding="utf-8-sig") as handle:
            records = json.load(handle)
        if not isinstance(records, dict):
            raise ValueError
        return records
    except (OSError, ValueError) as error:
        raise PermissionError("Configuration des comptes indisponible.") from error


def permissions(actor, requested_role="technician"):
    name = actor.split("/", 1)[0]
    records = accounts()
    record = records.get(name, {}) if records is not None else {"role": requested_role}
    role = record.get("role") if isinstance(record, dict) else None
    if role not in ("reader", "technician"):
        raise PermissionError("Compte sans accès au SAN.")
    documents = record.get("documents", [DOCUMENT])
    if not isinstance(documents, list) or not all(isinstance(doc, str) for doc in documents):
        raise PermissionError("Périmètre documentaire invalide.")
    if requested_role == "reader" or name.startswith("telegram-"):
        role = "reader"
    return role, frozenset(documents)
