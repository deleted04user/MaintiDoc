from base64 import b64encode
from html import escape
import logging
import time
from uuid import uuid4

import streamlit as st
import streamlit.components.v1 as components
from streamlit.logger import get_logger
from langgraph.types import Command
from PIL.Image import DecompressionBombError

from maintidoc.corpus import DOCUMENT, EQUIPMENT, EQUIPMENT_DOCUMENTS, normalize_photo
from maintidoc.access import identify
from maintidoc.maintenance import Maintenance
from maintidoc.permissions import permissions
from maintidoc.processing import processing_deadline
from maintidoc.retrieval import Index
from maintidoc.workflow import build_workflow

st.set_page_config(page_title="MaintiDoc", layout="wide")
st.title("MaintiDoc")
st.caption("Assistant documentaire de maintenance • SAN-LAB 2000 • Banc d’essai fictif")


@st.cache_resource
def resources(_index_factory):
    return _index_factory(), Maintenance()


account, role = identify()
try:
    index, maintenance = resources(globals().get("index_factory", Index))
    role, documents = permissions(account, role)
    if not index.documents():
        st.info("Le manuel doit être indexé avant la première recherche.")
        st.code("python -m maintidoc.retrieval", language="powershell")
        st.stop()
    equipment_options = [name for name in EQUIPMENT_DOCUMENTS if index.equipment_scope(documents, name)]
except (OSError, ValueError, RuntimeError):
    st.error("Le stockage documentaire ou la configuration des comptes est indisponible.")
    st.stop()
session = st.session_state
if session.get("account_owner") != account:
    session.account_owner = account
    session.actor = f"{account}/{uuid4().hex}"
    session.graph = build_workflow(index, maintenance)
    session.config = None
    session.result = {}
    session.pending = False

if ((session.pending and role != "technician")
        or not index.current(session.result.get("evidence", []), documents)
        or session.get("previous_documents", documents) != documents):
    if session.config:
        session.graph.checkpointer.delete_thread(session.config["configurable"]["thread_id"])
    session.config = None
    session.result = {}
    session.pending = False
    st.warning("Les accès ou la révision du document ont changé. Relancez la recherche.")
session.previous_documents = documents

main, sources = st.columns([3, 2], gap="large")
with main:
    st.subheader("Diagnostic documentaire")
    with st.form("question"):
        equipment = equipment_options[0] if equipment_options else EQUIPMENT
        if len(equipment_options) > 1:
            equipment = st.selectbox("Équipement documentaire", equipment_options, disabled=session.pending)
        question = st.text_area("Question sur le SAN" if equipment == EQUIPMENT else "Question sur le simulateur",
                                placeholder="Que signifie l’alarme AL-01 ?" if equipment == EQUIPMENT else None,
                                max_chars=1200, disabled=session.pending)
        upload = st.file_uploader("Photo du panneau ou du composant", type=["png", "jpg", "jpeg", "webp"],
                                  disabled=session.pending)
        prepare = st.checkbox("Préparer un ticket", disabled=session.pending or role != "technician")
        submit = st.form_submit_button("Interroger le manuel", type="primary", disabled=session.pending)
    if submit:
        if not question.strip():
            st.warning("Saisissez une question.")
        else:
            try:
                photo = normalize_photo(upload) if upload else None
            except (OSError, ValueError, DecompressionBombError):
                st.error("Photo illisible ou trop volumineuse.")
            else:
                config = {"configurable": {"thread_id": uuid4().hex}, "recursion_limit": 14}
                try:
                    started = time.monotonic()
                    with st.spinner("Recherche dans le manuel…"), processing_deadline():
                        result = session.graph.invoke({
                            "question": question.strip(), "photo": photo, "actor": session.actor,
                            "equipment_id": equipment, "ticket_requested": prepare, "role": role,
                        }, config)
                except (OSError, ValueError, RuntimeError, ImportError, ExceptionGroup):
                    st.error("Recherche indisponible. Vérifiez Qdrant, l’index et les modèles de recherche.")
                    session.graph.checkpointer.delete_thread(config["configurable"]["thread_id"])
                else:
                    get_logger("maintidoc.audit").log(
                        logging.INFO, "search role=%s elapsed_ms=%d sources=%d draft=%s vision=%s",
                        role, (time.monotonic()-started)*1000, len(result.get("evidence", [])),
                        bool(result.get("draft")), result.get("generation_result", "not_run"))
                    if session.config:
                        session.graph.checkpointer.delete_thread(
                            session.config["configurable"]["thread_id"])
                    session.result = result
                    session.config = config
                    session.pending = bool(result.get("__interrupt__"))
                    st.rerun()

    result = session.result
    if result:
        st.divider()
        st.subheader("Réponse")
        if result.get("response_note"):
            st.info(result["response_note"])
        for status in result.get("statuses", []):
            st.warning(status)
        answer = result.get("answer", {})
        for claim in answer.get("claims", []):
            st.text(f'[{claim["source"]}] {claim["statement"]}')
        if answer.get("clarification"):
            st.warning(answer["clarification"])
        if result.get("tool_error"):
            st.warning(result["tool_error"])

        mcp = result.get("tool_result", {})
        if "get_equipment_history" in mcp:
            with st.expander("Historique des interventions simulées", expanded=True):
                for item in mcp["get_equipment_history"]["history"]:
                    st.text(f'{item["incident"]} · {item["date"]} · {item["asset"]}')
                    st.caption(item["observation"])
        if "get_open_tickets" in mcp:
            with st.expander("Tickets ouverts (simulation)", expanded=True):
                tickets = mcp["get_open_tickets"]["tickets"]
                if tickets:
                    for ticket in tickets:
                        st.text(f'{ticket["title"]} · {ticket["ticket_id"][:8]}')
                        st.text(ticket["description"])
                else:
                    st.caption("Aucun ticket ouvert.")

        if session.pending:
            draft = result["draft"]
            st.subheader("Ticket à valider")
            st.caption(draft["equipment_id"])
            st.text(draft["title"])
            st.text(draft["description"])
            retry = session.graph.get_state(session.config).next == ("create",)
            approve, reject = st.columns(2)
            accepted = approve.button("Réessayer la création" if retry else "Approuver et créer",
                                      type="primary")
            declined = reject.button("Refuser le brouillon", disabled=retry)
            if accepted or declined:
                try:
                    with processing_deadline():
                        session.result = session.graph.invoke(None if retry else Command(resume=accepted),
                                                              session.config)
                except PermissionError:
                    session.graph.checkpointer.delete_thread(session.config["configurable"]["thread_id"])
                    session.result = {}
                    session.config = None
                    session.pending = False
                    st.error("Approbation invalide ou expirée. Préparez un nouveau brouillon.")
                except (RuntimeError, OSError, TimeoutError, ValueError, ExceptionGroup):
                    st.error("Création indisponible. Vérifiez le service de maintenance avant de réessayer.")
                else:
                    session.pending = False
                    st.rerun()
        elif result.get("ticket"):
            st.success(f'Ticket créé · {result["ticket"]["ticket_id"]}')
        elif result.get("approved") is False:
            st.info("Brouillon refusé.")

with sources:
    st.subheader("Sources")
    evidence = session.result.get("evidence", [])
    cited = {claim["source"] for claim in session.result.get("answer", {}).get("claims", [])}
    if not evidence:
        st.caption(f"Les extraits du manuel {DOCUMENT} apparaîtront ici.")
    downloads = {}
    for number, row in enumerate(evidence, 1):
        if not index.current([row], documents):
            continue
        with st.expander(f'[{number}] {row["element_id"]} · p. {row["page"]}',
                         expanded=number in cited or (not cited and number == 1)):
            st.caption(f'{row["document_id"]} · révision {row["revision"]} · {row["kind"]} · {row["filename"]}')
            st.caption(f'Empreinte SHA-256 {row["sha256"]}')
            if row.get("image"):
                try:
                    encoded = b64encode(index.image_path(row, documents).read_bytes()).decode("ascii")
                    label = escape(row["element_id"], quote=True)
                    st.html(f'<img alt="{label}" src="data:image/png;base64,{encoded}" style="width:100%">')
                except OSError:
                    st.warning("Figure indisponible.")
            st.text(row["text"])
            for claim in session.result.get("answer", {}).get("claims", []):
                if claim["source"] == number and claim["quote"] != claim["statement"]:
                    st.caption(f'Citation vérifiée — « {claim["quote"]} »')
            downloads.setdefault(row["document_id"], row)
    for document_id, row in downloads.items():
        if st.button(f"Préparer le PDF {document_id}"):
            try:
                source = index.source_path(row, documents).read_bytes()
            except OSError:
                st.warning("PDF source indisponible.")
            else:
                # Deliver protected bytes to this session without a shared media URL.
                filename = escape(row["filename"], quote=True)
                encoded = b64encode(source).decode("ascii")
                components.html(f'<a download="{filename}" href="data:application/pdf;base64,{encoded}">'
                                f'Télécharger {filename}</a>', height=35)
