"""Private, read-only Telegram client. Use a Qdrant server for concurrent web access."""
import os
from time import sleep
from uuid import uuid4

import httpx

from .corpus import EQUIPMENT
from .maintenance import Maintenance
from .permissions import accounts
from .processing import processing_deadline
from .retrieval import Index
from .workflow import build_workflow


def reply(update, allowed, graph):
    msg = update.get("message", {})
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    if chat.get("type") != "private" or str(chat_id) not in allowed:
        return None
    question = msg.get("text", "").strip()[:1200]
    if not question:
        return None
    thread = uuid4().hex
    try:
        with processing_deadline():
            state = graph.invoke({"question": question, "role": "reader", "actor": f"telegram-{chat_id}/{thread}",
                                  "equipment_id": EQUIPMENT}, {"configurable": {"thread_id": thread}})
        answer = state["answer"]
        lines = list(state.get("statuses", []))
        if state.get("response_note"):
            lines.append(state["response_note"])
        for claim in answer["claims"]:
            row = state["evidence"][claim["source"] - 1]
            lines.append(f'{claim["statement"]} ({row["document_id"]} révision {row["revision"]}, '
                         f'p. {row["page"]}, {row["element_id"]})')
        if answer["clarification"]:
            lines.append(answer["clarification"])
        data = state.get("tool_result", {})
        if "get_equipment_history" in data:
            lines.append("Historique simulé")
            lines.extend(f'{row["incident"]} · {row["date"]} · {row["asset"]} · {row["observation"]}'
                         for row in data["get_equipment_history"]["history"])
        if "get_open_tickets" in data:
            lines.append("Tickets ouverts (simulation)")
            rows = data["get_open_tickets"]["tickets"]
            lines.extend(f'{row["ticket_id"]} · {row["title"]}' for row in rows)
            if not rows:
                lines.append("Aucun ticket ouvert.")
        if state.get("tool_error"):
            lines.append(state["tool_error"])
        text = "\n".join(lines) or "Aucune preuve documentaire accessible."
    except PermissionError:
        text = "Compte sans accès au SAN."
    except (OSError, RuntimeError, ValueError, ImportError, ExceptionGroup):
        text = "Recherche ou service de maintenance indisponible. Réessayez plus tard."
    finally:
        graph.checkpointer.delete_thread(thread)
    return {"chat_id": chat_id, "text": text[:4000]}


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    allowed = {value.strip() for value in os.getenv("TELEGRAM_CHAT_IDS", "").split(",") if value.strip()}
    if not token or not allowed or accounts() is None:
        raise SystemExit("Configurez le jeton Telegram, les chats privés et les comptes MaintiDoc.")
    index = Index()
    graph = build_workflow(index, Maintenance())
    offset = 0
    try:
        with httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", timeout=40) as api:
            while True:
                try:
                    response = api.post("getUpdates", json={"offset": offset, "timeout": 25})
                    response.raise_for_status()
                    for update in response.json()["result"]:
                        offset = update["update_id"] + 1
                        result = reply(update, allowed, graph)
                        if result:
                            api.post("sendMessage", json=result).raise_for_status()
                except (httpx.HTTPError, ValueError, KeyError) as error:
                    # HTTP exception messages can contain the bot token in their URL.
                    status = getattr(getattr(error, "response", None), "status_code", None)
                    print(f"Telegram indisponible ({status or type(error).__name__}).", flush=True)
                    if status in (401, 403):
                        break
                    sleep(5)
    finally:
        index.client.close()


if __name__ == "__main__":
    main()
