"""X.Art local intelligence engine — runs entirely on the device.

Layers (all offline):
  nlu         trilingual intent + slot extraction (fa / en / ar)
  retrieval   scored retrieval over the versioned Shad knowledge base
  planner     intent -> validated tool plan (never free-form actions)
  executor    runs tools, verifies the result, records the outcome
  memory      short / long / operational / knowledge, no secrets
  llama       GGUF model manager + llama.cpp bridge (active only if a model
              file is actually present; otherwise reports absence honestly)

Nothing here needs a network. A cloud API is never required and never assumed.
"""
import os

from . import answers
from .executor import Executor
from .llama import LlamaModel
from .memory import LayeredMemory
from .nlu import NLU
from .planner import Planner
from .retrieval import Retriever


class LocalEngine:
    """Facade used by Art. `chat()` returns a real, tool-backed answer."""

    def __init__(self, db, store, tools, guardian=None, lang="en"):
        self.db = db
        self.store = store
        self.tools = tools
        self.guardian = guardian
        try:
            lang = (store.load_settings() or {}).get("lang", lang) or lang
        except Exception:
            pass
        self.lang = lang
        self.nlu = NLU()
        self.retriever = Retriever(guardian)
        self.planner = Planner()
        self.executor = Executor(tools)
        self.memory = LayeredMemory(store)
        self.llama = LlamaModel(store)

    # ---------------------------------------------------------------- status
    def status(self):
        return {
            "engine": "xart_local_engine",
            "offline": True,
            "layers": ["nlu", "retrieval", "planner", "executor", "memory"],
            "knowledge_base": self.guardian.kb_status() if self.guardian else None,
            "llm": self.llama.status(),
            "memory": self.memory.stats(),
            "network_required": False,
        }

    # ---------------------------------------------------------------- chat
    def chat(self, text, account="", history=None):
        """Plan -> execute -> verify -> answer. Every step is real."""
        lang = self.nlu.detect_lang(text) or self.lang
        parsed = self.nlu.parse(text)
        intent = parsed["intent"]
        self.memory.remember_turn("user", text, lang)

        if intent in ("greeting", "thanks"):
            reply = answers.GREETING.get(lang, answers.GREETING["en"]) if intent == "greeting" else {
                "fa": "خواهش می‌کنم.", "en": "You're welcome.",
                "ar": "على الرحب والسعة."}.get(lang, "")
            plan, steps, results = {"intent": intent, "tool": None}, [], []
            self.memory.remember_turn("art", reply, lang)
            return self._result(reply, intent, parsed, lang, steps, results, plan)
        if intent == "help":
            reply = answers.HELP.get(lang, answers.HELP["en"])
            return self._result(reply, intent, parsed, lang, [], [], {"intent": intent, "tool": None})
        plan = self.planner.plan(intent, parsed, account)
        steps, results = [], []
        if plan["tool"]:
            out = self.executor.run(plan, parsed)
            steps = out["steps"]
            results = out["results"]
            if out.get("answer"):
                reply = out["answer"]
            elif out.get("verified", {}).get("ok") is False:
                reply = {"fa": "نتیجه ابزار با انتظار تطبیق نداشت؛ عددی گزارش نمی‌کنم.",
                         "en": "The tool result failed verification, so I report no number.",
                         "ar": "لم تتحقق نتيجة الأداة؛ لا أذكر أرقاماً."}[lang]
            else:
                reply = answers.format_answer(intent, lang, account, results[0] if results else {})
                if not reply:
                    reply = self._answer_from(intent, parsed, out)
        else:
            # No tool applies: answer from the knowledge base, or say so honestly.
            hit = self.retriever.best(text)
            if hit:
                reply = hit["explain"].get(lang) or hit["explain"].get("en") or ""
                steps = [{"step": "retrieval", "kb_id": hit["id"], "score": hit["score"]}]
            else:
                reply = self._no_answer(lang)
        self.memory.remember_turn("art", reply, lang)
        return self._result(reply, intent, parsed, lang, steps, results, plan)

    def _result(self, reply, intent, parsed, lang, steps, results, plan):
        return {
            "reply": reply,
            "intent": intent,
            "slots": parsed["slots"],
            "confidence": parsed["confidence"],
            "lang": lang,
            "steps": steps,
            "results": results,
            "plan": plan,
            "offline": True,
            "llm_used": False,
            "memory_used": self.memory.short_count(),
        }

    # ---------------------------------------------------------------- helpers
    def _answer_from(self, intent, parsed, out):
        return out.get("summary") or self._no_answer(self.lang)

    def _no_answer(self, lang):
        return {
            "fa": "برای این پرسش داده معتبری ندارم؛ از داشبورد یا صفحه «حساب‌ها» مقدار دقیق را ببینید.",
            "en": "I have no verified data for that. Check the dashboard or the Accounts page for the exact value.",
            "ar": "لا أملك بيانات موثوقة لذلك. راجع لوحة المعلومات أو صفحة الحسابات للقيمة الدقيقة.",
        }.get(lang, "")

    def answer_stream_steps(self, text, account=""):
        """Progress steps the UI can render while Art works (no fake waiting)."""
        out = self.chat(text, account)
        return out["steps"], out


def create(db, store, tools, guardian=None, lang="en"):
    return LocalEngine(db, store, tools, guardian, lang)
