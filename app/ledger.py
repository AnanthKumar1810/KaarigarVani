"""One SQLite transaction covers revision checking, events and retry receipts."""
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .parser import Action, CATALOG, Clarify, parse

EDIT_KINDS = ("add", "set", "remove", "payment")

def totals(state):
    total = sum(state["items"].values())
    paid = sum(state["payments"])
    return {"total_paise": total, "paid_paise": paid, "due_paise": total - paid}

def money(paise, lang):
    whole, fraction = divmod(paise, 100)
    if lang == "te-IN":
        return f"{whole} రూపాయలు" + (f" {fraction} పైసలు" if fraction else "")
    return f"{whole} rupees" + (f" and {fraction} paise" if fraction else "")

def summary(state, lang):
    amounts = totals(state)
    total, paid, due = (money(value, lang) for value in amounts.values())
    if lang == "te-IN":
        return f"మొత్తం {total}. చెల్లింపు {paid}. బాకీ {due}."
    return f"Total {total}. Paid {paid}. Due {due}."

def readback(kind, action, state, lang):
    te = lang == "te-IN"
    name = CATALOG[action.target][0] if te and action.target in CATALOG else action.target
    price = money(action.paise, lang)
    templates = {
        "create": (f"Draft created for {name}.", f"{name} జాబ్ కార్డ్ తెరిచాను."),
        "add": (f"Added {name} for {price}.", f"{name}, {price} జోడించాను."),
        "set": (f"Set {name} to {price}.", f"{name} ధర {price} గా మార్చాను."),
        "remove": (f"Removed {name}.", f"{name} తీసేశాను."),
        "payment": (f"Recorded payment of {price}.", f"{price} చెల్లింపు నమోదు చేశాను."),
        "undo": ("Last edit undone.", "చివరి మార్పు రద్దయింది."),
        "save": ("Job card finalized.", "జాబ్ కార్డ్ సేవ్ అయింది."),
    }
    return templates[kind][int(te)] + (f" {summary(state, lang)}" if kind != "create" else "")

class Conflict(Exception):
    pass

class Ledger:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    card TEXT NOT NULL, revision INTEGER NOT NULL,
                    command_id TEXT NOT NULL, kind TEXT NOT NULL,
                    details TEXT NOT NULL, state TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    PRIMARY KEY(card, revision), UNIQUE(card, command_id)
                );
                CREATE TABLE IF NOT EXISTS receipts (
                    card TEXT NOT NULL, command_id TEXT NOT NULL,
                    request TEXT NOT NULL, response TEXT NOT NULL,
                    PRIMARY KEY(card, command_id)
                );
            """)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def current(conn, card):
        row = conn.execute("SELECT state FROM events WHERE card=? ORDER BY revision DESC LIMIT 1", (card,)).fetchone()
        return json.loads(row["state"]) if row else None

    @staticmethod
    def public(state):
        if state is None:
            return None
        return {**{k: v for k, v in state.items() if k != "undo_stack"}, **totals(state),
                "can_undo": bool(state["undo_stack"]) and not state["finalized"]}

    def get(self, card):
        with closing(self.connect()) as conn:
            return self.public(self.current(conn, card))

    def list_cards(self):
        with closing(self.connect()) as conn:
            rows = conn.execute("""
                SELECT card, state FROM events e
                WHERE revision=(SELECT MAX(revision) FROM events WHERE card=e.card)
                ORDER BY rowid DESC
            """).fetchall()
        return [{"id": r["card"], "card": self.public(json.loads(r["state"]))} for r in rows]

    def events(self, card):
        with closing(self.connect()) as conn:
            rows = conn.execute("""
                SELECT revision, command_id, kind, details, created_at FROM events
                WHERE card=? ORDER BY revision
            """, (card,)).fetchall()
        return [{**dict(row), "details": json.loads(row["details"])} for row in rows]

    def execute(self, card, req):
        fingerprint = req.model_dump_json()
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            receipt = conn.execute("SELECT request, response FROM receipts WHERE card=? AND command_id=?",
                                   (card, str(req.command_id))).fetchone()
            if receipt:
                if receipt["request"] != fingerprint:
                    raise Conflict("This command ID already belongs to a different request.")
                return {**json.loads(receipt["response"]), "replayed": True}

            state = self.current(conn, card)
            revision = state["revision"] if state else 0
            if revision != req.expected_revision:
                raise Conflict("The job card changed. Reload it and check the amounts before trying again.")

            try:
                action = parse(req.transcript, list(state["items"]) if state else [])
                status, message, state, event = self.apply(state, action, req)
            except Clarify as exc:
                status, message, event = "clarify", str(exc), None

            if event:
                kind, details = event
                state["revision"] = revision + 1
                conn.execute("""
                    INSERT INTO events(card, revision, command_id, kind, details, state)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (card, state["revision"], str(req.command_id), kind, json.dumps(details), json.dumps(state)))
            result = {"status": status, "message": message, "card": self.public(state), "replayed": False}
            conn.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)",
                         (card, str(req.command_id), fingerprint, json.dumps(result)))
            return result

    def apply(self, state, action, req):
        kind = action.kind
        lang = req.language
        te = lang == "te-IN"
        if kind == "create":
            if state:
                raise Clarify("This card is already open. Choose New card to start another.")
            state = {"vehicle": action.target, "items": {}, "payments": [], "finalized": False,
                     "pending": None, "undo_stack": []}
            return "applied", readback(kind, action, state, lang), state, ("create", asdict(action))
        if not state:
            raise Clarify("Start a new job, for example New job for Activa.")
        if kind == "review":
            return "review", summary(state, lang), state, None
        pending = state["pending"]
        if kind in ("confirm", "cancel"):
            if not pending or req.confirmation_token != pending["token"]:
                raise Clarify("There is no matching confirmation. Review the current prompt or repeat the action.")
            state["pending"] = None
            if kind == "cancel":
                return "cancelled", ("రద్దు చేశాను." if te else "Cancelled."), state, ("cancel", {"proposal": pending})
            action = Action(**pending["action"])
            event = self.commit(state, action, req)
            event[1]["confirmed_token"] = pending["token"]
            return "applied", readback(action.kind, action, state, lang), state, event
        if pending:
            raise Clarify("Confirm or cancel the pending action first.")
        if state["finalized"]:
            raise Clarify("This card is finalized. You can review it or open a new card.")

        old = state["items"].get(action.target)
        if kind == "add" and old is not None:
            raise Clarify(f"{action.target} is already on the card. Say Set {action.target} to the new price.")
        if kind == "set" and old == action.paise:
            return "unchanged", ("ధర మారలేదు. " if te else "Price unchanged. ") + summary(state, lang), state, None
        if kind == "payment" and action.paise > totals(state)["due_paise"]:
            raise Clarify("That amount exceeds the balance due. Give an amount within the balance.")
        if kind == "undo" and not state["undo_stack"]:
            raise Clarify("There are no edits to undo.")
        if kind == "save" and not state["items"]:
            raise Clarify("Add at least one charge before finalizing.")
        if kind == "remove" and old > totals(state)["due_paise"]:
            raise Clarify("Removing this charge would make the total smaller than payments already recorded.")
        if kind == "set" and old - action.paise > totals(state)["due_paise"]:
            raise Clarify("That price would make the total smaller than payments already recorded.")
        unusual = kind == "set" and (action.paise * 5 < old or action.paise > 5 * old)
        if kind in ("remove", "save") or unusual:
            name = CATALOG[action.target][0] if te and action.target else action.target
            new_price = money(action.paise, lang)
            prior_price = money(old, lang) if old is not None else ""
            prompts = {
                "remove": (f"Remove {name}, currently {prior_price}?", f"{name}, {prior_price}, తీసేయాలా?"),
                "set": (f"Change {name} from {prior_price} to {new_price}?",
                        f"{name} ధర {prior_price} నుంచి {new_price} కి మార్చాలా?"),
                "save": (f"Finalize this job card? {summary(state, lang)}",
                         f"జాబ్ కార్డ్ సేవ్ చేయాలా? {summary(state, lang)}"),
            }
            message = prompts[kind][int(te)] + (" అవును లేదా వద్దు చెప్పండి." if te else " Say confirm or cancel.")
            state["pending"] = {"token": str(uuid4()), "action": asdict(action), "prompt": message}
            return "confirmation", message, state, ("proposal", {"proposal": state["pending"]})

        event = self.commit(state, action, req)
        return "applied", readback(kind, action, state, lang), state, event

    @staticmethod
    def commit(state, action, req):
        kind = action.kind
        details = asdict(action)
        if kind in EDIT_KINDS:
            state["undo_stack"].append({
                "items": state["items"].copy(), "payments": state["payments"].copy(),
                "command_id": str(req.command_id),
            })
        if kind in ("add", "set"):
            state["items"][action.target] = action.paise
        elif kind == "remove":
            del state["items"][action.target]
        elif kind == "payment":
            state["payments"].append(action.paise)
        elif kind == "undo":
            previous = state["undo_stack"].pop()
            details["undone_command_id"] = previous["command_id"]
            state["items"], state["payments"] = previous["items"], previous["payments"]
        elif kind == "save":
            state["finalized"] = True
        return kind, details

