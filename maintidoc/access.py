import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets

import streamlit as st

from .permissions import accounts


def identify():
    try:
        records = accounts()
    except PermissionError:
        st.error("Configuration des comptes indisponible.")
        st.stop()
    if records is None:
        if st.get_option("server.address") not in {"127.0.0.1", "::1", "localhost"}:
            st.error("Des comptes configurés sont requis pour cette adresse d’écoute.")
            st.stop()
        return "local", "technician"
    user = st.session_state.get("account")
    record = records.get(user, {})
    if (not isinstance(record, dict) or not record.get("sha256")
            or st.session_state.get("credential_version") != record["sha256"]):
        if user is not None:
            st.session_state.clear()
        with st.form("login"):
            name = st.text_input("Compte")
            key = st.text_input("Clé personnelle", type="password")
            if st.form_submit_button("Connexion"):
                record = records.get(name, {})
                digest = hashlib.sha256(key.encode()).hexdigest()
                if (isinstance(record, dict) and isinstance(record.get("sha256"), str)
                        and hmac.compare_digest(record["sha256"], digest)):
                    st.session_state.account = name
                    st.session_state.credential_version = digest
                    st.rerun()
                st.error("Identifiants invalides.")
        st.stop()
    role = record.get("role")
    if role not in ("reader", "technician"):
        st.error("Accès refusé.")
        st.stop()
    if st.sidebar.button("Déconnexion"):
        st.session_state.clear()
        st.rerun()
    return user, role


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Prépare deux comptes de démonstration.")
    parser.add_argument("--coursework", action="store_true", help="Accorde le corpus pédagogique supplémentaire")
    args = parser.parse_args()
    folder = Path(os.getenv("MAINTIDOC_DATA", ".maintidoc"))
    folder.mkdir(parents=True, exist_ok=True)
    if any((folder / filename).exists() for filename in ("accounts.json", "login-keys.json")):
        raise SystemExit("Les fichiers de comptes existent déjà. Choisissez un nouveau MAINTIDOC_DATA.")
    keys = {r: secrets.token_urlsafe(32) for r in ("reader", "technician")}
    records = {role: {"role": role, "sha256": hashlib.sha256(key.encode()).hexdigest()}
               for role, key in keys.items()}
    if args.coursework:
        from .corpus import DOCUMENT
        from .coursework import documents

        corpus = list(documents())
        records["reader"]["documents"] = [DOCUMENT, *[d["document_id"] for d in corpus if d["family"] == "SAN"]]
        records["technician"]["documents"] = [DOCUMENT, *[d["document_id"] for d in corpus]]
    with (folder / "accounts.json").open("x", encoding="utf-8") as handle:
        json.dump(records, handle, indent=2)
    with (folder / "login-keys.json").open("x", encoding="utf-8") as handle:
        json.dump(keys, handle, indent=2)
