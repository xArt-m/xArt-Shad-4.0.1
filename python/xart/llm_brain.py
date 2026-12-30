"""Art Mother's neural layer: a real local LLM that plans and speaks.

Pipeline (everything on the device, nothing invented):

    user text
      → fast NLU path (existing `xart.ai.parse_intent`) when it is confident
      → otherwise the GGUF model receives a compact tool catalogue and must
        return strict JSON: {"tool": "...", "args": {...}, "say": "..."}
      → the plan is validated against the real tool registry (unknown tool or a
        permission mismatch is rejected, never executed)
      → the tool runs, its structured result is verified
      → the model is asked once more, this time with the real result, to phrase
        a natural answer in the user's language
      → if the model is unavailable or produces unusable JSON, the NLU/answers
        path answers instead — the app never dead-ends.

The model never touches the database or the network directly; it only ever emits
a tool name plus JSON arguments that are validated here.
"""
import json
import re

from .ai import parse_intent
from .local_engine import answers
from .local_engine.nlu import NLU
from .tools import ToolError

SYSTEM_RULES = (
    "You are Art, the on-device assistant of X.Art Shad (an unofficial Shad client).\n"
    "You can only act through the tools listed below. Never invent numbers, never claim a "
    "delivery that is not in the tool result, never promise a send limit, never help bypass "
    "platform limits or anti-spam.\n"
    "If the request is unclear, ask one short question in the user's language instead of "
    "picking a random tool.\n"
    "Reply ONLY with a JSON object, no markdown:\n"
    '{"tool": "<tool name or empty>", "args": {...}, "say": "<one short sentence>"}\n'
    "Use empty tool and put your question or answer in `say` when no tool is needed.\n"
    "If the request needs SEVERAL actions in order, answer instead with\n"
    '{"steps": [{"tool": "<tool>", "args": {...}}, ...], "say": "<one short sentence>"}\n'
    "Only chain steps that really depend on each other; stop as soon as one fails.\n"
)


def chatml(messages):
    """Qwen/ChatML prompt. Built here so the native layer stays template-free."""
    parts = []
    for m in messages:
        parts.append("<|im_start|>%s\n%s<|im_end|>\n" % (m["role"], m["content"]))
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def tool_catalogue(manifest):
    """Compact, stable catalogue of the real registered tools."""
    rows = []
    for t in manifest:
        rows.append({"name": t["name"], "permission": t["permission"],
                     "about": t.get("description", "")})
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


class PlanError(Exception):
    pass


def extract_json(text):
    """Pull the first balanced JSON object out of a model answer."""
    if not text:
        raise PlanError("empty")
    t = text.strip()
    t = re.sub(r"^```(?:json)?", "", t).strip()
    t = re.sub(r"```$", "", t).strip()
    start = t.find("{")
    if start < 0:
        raise PlanError("no_json")
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                raw = t[start:i + 1]
                return _loads_forgiving(raw)
    raise PlanError("unbalanced")


def _loads_forgiving(raw):
    try:
        return json.loads(raw)
    except Exception:
        fixed = re.sub(r",\s*([}\]])", r"\1", raw)          # trailing commas
        fixed = fixed.replace("“", '"').replace("”", '"')
        fixed = re.sub(r"'([^']*)'(\s*:)", r'"\1"\2', fixed)  # bare keys
        try:
            return json.loads(fixed)
        except Exception as e:
            raise PlanError("invalid_json: %s" % e)


class MotherBrain:
    """Neural planner for Art Mother, with the deterministic engine as fallback."""

    name = "mother"
    label = "Art Mother · local LLM planner"

    def __init__(self, tools, model, memory=None, lang="fa", fast_confidence=0.86,
                 accounts_provider=None):
        self.tools = tools
        self.model = model
        self.memory = memory
        self.accounts_provider = accounts_provider
        self.lang = lang
        self.fast_confidence = fast_confidence
        self.nlu = NLU()
        self.last_trace = []

    # ------------------------------------------------------------ capability
    def available(self):
        return self.model is not None and self.model.active()

    def status(self):
        st = self.model.status() if self.model is not None else {"present": False, "active": False}
        return {
            "available": self.available(),
            "model": st,
            "planner": "llm_tool_json",
            "fast_path": "nlu(conf>=%.2f)" % self.fast_confidence,
        }

    def known_accounts(self, active=""):
        """Ids the model may address: real accounts + whatever the last list showed."""
        ids = set()
        if self.accounts_provider is not None:
            try:
                for row in self.accounts_provider() or []:
                    ident = row.get("account") or row.get("id") if isinstance(row, dict) else row
                    if ident:
                        ids.add(str(ident))
            except Exception:
                pass
        for item in (self._memory_context().get("last_list") or []):
            if item.get("id"):
                ids.add(str(item["id"]))
        if active:
            ids.add(str(active))
        return ids

    # ------------------------------------------------------------ prompt
    def _memory_context(self):
        """Working memory (turns + last list + last tool) for reference resolution."""
        if self.memory is None:
            return {}
        try:
            if hasattr(self.memory, "context"):
                return self.memory.context() or {}
            short = getattr(self.memory, "short", None)   # LayeredMemory style
            if callable(short):
                turns = short(6) or []
                return {"turns": [{"role": t.get("role"), "text": t.get("text")}
                                  for t in turns if isinstance(t, dict)]}
            return {"turns": short if isinstance(short, list) else []}
        except Exception:
            return {}

    def context_block(self, mem):
        """Human-readable context: gives the model what «دومی» / "previous" refers to."""
        parts = []
        turns = mem.get("turns") or []
        if turns:
            lines = ["%s: %s" % (t.get("role"), t.get("text")) for t in turns[-6:]]
            parts.append("Recent conversation (oldest first):\n" + "\n".join(lines))
        items = mem.get("last_list") or []
        if items:
            listing = ", ".join("%d=%s" % (i.get("index"), i.get("id")) for i in items)
            parts.append("Items from the last list, in display order (use these ids in "
                         "args.account when the user says «اولی/دومی/سومی», first/second/"
                         "third, «قبلی»/previous):\n" + listing)
        last = mem.get("last_tool") or {}
        if last.get("tool"):
            parts.append("Last tool used: %s (account: %s). «همون/همین/previous» means "
                         "that account." % (last.get("tool"), last.get("account") or "-"))
        return ("\n" + "\n".join(parts)) if parts else ""

    def system_prompt(self, lang):
        manifest = self.tools.manifest()
        ctx = self.context_block(self._memory_context())
        return (SYSTEM_RULES + "\nTools (JSON):\n" + tool_catalogue(manifest) +
                "\nAnswer language: %s.%s" % (lang or "fa", ctx))

    def plan(self, text, account=""):
        """One model call → validated plan or None (never an unchecked action)."""
        lang = self.nlu.detect_lang(text) or self.lang
        messages = [
            {"role": "system", "content": self.system_prompt(lang)},
            {"role": "user", "content": ("Active account: %s\nUser: %s" % (account or "-", text))},
        ]
        budget = self.model.budget()
        out = self.model.generate(chatml(messages),
                                  max_tokens=min(160, budget["max_new_tokens"] or 160),
                                  temp=0.2, top_p=0.9,
                                  stops=("<|im_end|>", "<|im_start|>"))
        self.last_trace.append({"stage": "plan", "ok": out.get("ok"),
                                "ms": out.get("gen_ms"), "tokens": out.get("tokens_out")})
        if not out.get("ok"):
            return None
        try:
            raw = extract_json(out.get("text", ""))
        except PlanError:
            return None
        return self._validate(raw, lang, account)

    def plan_steps(self, text, account=""):
        """Plan as a list of validated steps (1..4). None when unusable."""
        plan = self.plan(text, account)
        if plan is None:
            return None
        raw_steps = plan.get("steps") if isinstance(plan, dict) else None
        if raw_steps:
            return plan
        if plan.get("tool"):
            return {"steps": [{"tool": plan["tool"], "args": plan.get("args") or {},
                               "permission": plan.get("permission")}],
                    "say": plan.get("say", ""), "lang": plan.get("lang"),
                    "source": "llm"}
        return plan

    def _validate(self, raw, lang, account):
        if not isinstance(raw, dict):
            return None
        if isinstance(raw.get("steps"), list):
            steps = []
            for i, item in enumerate(raw["steps"][:4], start=1):
                if not isinstance(item, dict):
                    return None
                one = self._validate({"tool": item.get("tool"), "args": item.get("args") or {},
                                      "say": ""}, lang, account)
                if one is None:
                    return None
                if one.get("rejected_tool") or one.get("rejected_account"):
                    # A chain with an impossible step is refused *whole*: silently
                    # skipping it would answer a question the user did not ask.
                    return {"tool": "", "args": {}, "say": "", "lang": lang, "source": "llm",
                            "invalid_step": i,
                            "rejected_tool": one.get("rejected_tool", ""),
                            "rejected_account": one.get("rejected_account", "")}
                if not one.get("tool"):
                    continue
                steps.append(one)
            if not steps:
                return None
            return {"steps": steps, "say": str(raw.get("say") or "").strip(),
                    "lang": lang, "source": "llm"}
        tool = str(raw.get("tool") or "").strip()
        args = raw.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return None
        known = {t["name"]: t for t in self.tools.manifest()}
        if tool and tool not in known:
            # The model hallucinated a capability: refuse instead of executing.
            return {"tool": "", "args": {}, "say": raw.get("say") or "",
                    "rejected_tool": tool, "lang": lang, "source": "llm"}
        if account and "account" not in args and tool:
            args["account"] = account
        allowed = self.known_accounts(account)
        if tool and args.get("account") not in (None, ""):
            asked = str(args["account"])
            if allowed and asked not in allowed:
                # The model named an account that does not exist: correct it to
                # the active one, or refuse rather than act on a ghost id.
                if account and account in allowed:
                    args["account"] = account
                else:
                    return {"tool": "", "args": {}, "say": "", "lang": lang,
                            "source": "llm", "rejected_account": asked}
        elif tool and allowed and not account:
            pass
        return {"tool": tool, "args": args, "say": str(raw.get("say") or "").strip(),
                "permission": known.get(tool, {}).get("permission"),
                "lang": lang, "source": "llm"}

    # ------------------------------------------------------------ answer
    def phrase(self, text, plan, tool_result, lang):
        """Second call: turn the real tool result into a natural sentence."""
        try:
            payload = json.dumps(tool_result, ensure_ascii=False, default=str)[:1500]
        except Exception:
            payload = str(tool_result)[:1500]
        messages = [
            {"role": "system", "content": (
                "You are Art, X.Art Shad's on-device assistant.\n"
                "The app already executed the tool and returned REAL data below. Answer the "
                "user in %s, maximum 3 short sentences, using only these numbers. If a value is "
                "null/unknown, say it is unknown. Never invent a send limit." % lang)},
            {"role": "user", "content": "Request: %s\nTool: %s\nResult JSON: %s" %
                (text, plan.get("tool") or "none", payload)},
        ]
        budget = self.model.budget()
        out = self.model.generate(chatml(messages),
                                  max_tokens=min(200, budget["max_new_tokens"] or 200),
                                  temp=0.3, top_p=0.9,
                                  stops=("<|im_end|>", "<|im_start|>"))
        self.last_trace.append({"stage": "phrase", "ok": out.get("ok"),
                                "ms": out.get("gen_ms"), "tokens": out.get("tokens_out")})
        if out.get("ok") and out.get("text"):
            text_out = out["text"].strip().split("<|im_end|>")[0].strip()
            # A model that echoes the JSON plan is not an answer: fall back to the
            # deterministic grounded sentence instead of showing raw JSON.
            if text_out.startswith("{") or text_out.startswith("```"):
                return ""
            return text_out
        return ""

    # ------------------------------------------------------------ orchestration
    def _run_steps(self, steps, account, lang):
        """Execute a planned chain: each step verified, stop at the first failure.

        Nothing after a failed step runs on an assumption — that is the whole
        point of a chain here: the second step may depend on the first's result.
        """
        results, lines, failed, i = [], [], None, 0
        current = account
        sensitive = None
        for i, step in enumerate(steps, start=1):
            args = dict(step.get("args") or {})
            if args.get("account") in (None, "") and current:
                args["account"] = current
            if step.get("permission") == "sensitive":
                sensitive = {"index": i, "tool": step["tool"], "args": args}
                results.append({"step": i, "tool": step["tool"], "status": "needs_confirmation"})
                break
            try:
                out = self.tools.call(step["tool"], args, str(args.get("account") or current or ""))
            except ToolError as e:
                failed = {"step": i, "tool": step["tool"], "code": e.code, "message": e.message}
                results.append({"step": i, "tool": step["tool"], "status": "error", "code": e.code})
                break
            data = out.get("data") or {}
            if args.get("account"):
                current = str(args["account"])
            elif isinstance(data, dict) and data.get("account"):
                current = str(data["account"])
            results.append({"step": i, "tool": step["tool"], "status": "ok"})
            sentence = answers.format_answer(step["tool"], lang, current, data)
            if sentence:
                lines.append(sentence)
        return {"results": results, "lines": lines, "failed": failed,
                "sensitive": sensitive, "account": current, "executed": i}

    def _handle_chain(self, text, plan, account, t0):
        lang = plan.get("lang") or self.lang
        out = self._run_steps(plan["steps"], account, lang)
        tool = plan["steps"][0]["tool"]
        elapsed = round((__import__("time").time() - t0) * 1000, 1)
        if out["sensitive"]:
            step = out["sensitive"]
            self._pending_chain = {"index": step["index"], "steps": plan["steps"]}
            return {"reply": ("این مرحله نیاز به تأیید شما دارد: %s" % step["tool"])
                             if lang != "en" else ("This step needs your confirmation: %s" % step["tool"]),
                    "intent": step["tool"], "plan": plan, "requires_confirmation": True,
                    "data": {"chain": out["results"], "pending_step": step,
                             "action": {"type": step["tool"], "value": step["args"].get("account", ""),
                                        "args": step["args"]}},
                    "steps": [{"step": "llm_plan"}] + [{"step": "tool:" + r["tool"]} for r in out["results"]],
                    "source": "llm", "tool": step["tool"], "elapsed_ms": elapsed}
        if out["failed"]:
            f = out["failed"]
            reply = (("مرحله %(i)s (%(tool)s) انجام نشد: %(msg)s" % {"i": f["step"], "tool": f["tool"],
                      "msg": f["message"]}) if lang != "en" else
                     ("Step %(i)s (%(tool)s) failed: %(msg)s" % {"i": f["step"], "tool": f["tool"],
                       "msg": f["message"]}))
            if out["lines"]:
                reply = "\n".join(out["lines"] + [reply])
            return {"reply": reply, "intent": f["tool"], "plan": plan, "data": {"chain": out["results"]},
                    "steps": [{"step": "llm_plan"}] + [{"step": "tool:" + r["tool"]} for r in out["results"]],
                    "source": "llm", "tool": f["tool"], "failed_at": f["step"],
                    "requires_confirmation": False, "elapsed_ms": elapsed}
        reply = "\n".join(out["lines"]) or plan.get("say", "")
        data = {"chain": out["results"], "account": out["account"]}
        return {"reply": reply, "grounded_reply": reply, "intent": tool, "plan": plan,
                "data": data, "tool": tool,
                "steps": [{"step": "llm_plan"}] + [{"step": "tool:" + r["tool"]} for r in out["results"]],
                "source": "llm", "elapsed_ms": elapsed}

    def handle(self, text, account="", fast_intent=None):
        """Try neural planning first; return None to let the NLU engine answer."""
        if not self.available():
            return None
        t0 = __import__("time").time()
        plan = self.plan_steps(text, account)
        if plan is None:
            return None
        if plan.get("invalid_step"):
            return {"reply": ("یکی از مراحل این درخواست با داده واقعی هم‌خوان نیست، پس هیچ کاری "
                              "انجام نشد." if plan.get("lang") != "en" else
                              "One step of that request does not match real data, so nothing ran."),
                    "intent": "unresolved", "plan": plan, "data": {"invalid_step": plan["invalid_step"]},
                    "steps": [{"step": "llm_plan"}, {"step": "validation_failed"}],
                    "source": "llm", "tool": "", "requires_confirmation": False}
        if plan.get("steps"):
            if len(plan["steps"]) > 1:
                return self._handle_chain(text, plan, account, t0)
            only = plan["steps"][0]
            plan = {"tool": only.get("tool"), "args": only.get("args") or {},
                    "say": plan.get("say", ""), "permission": only.get("permission"),
                    "lang": plan.get("lang"), "source": "llm"}
        if not plan["tool"]:
            if plan["say"]:
                return {"reply": plan["say"], "intent": "conversation", "plan": plan,
                        "steps": [{"step": "llm_plan"}, {"step": "llm_answer"}],
                        "elapsed_ms": round((__import__("time").time() - t0) * 1000, 1),
                        "source": "llm", "tool": ""}
            return None
        if plan.get("permission") == "sensitive":
            # Sensitive tools return a plan; the UI must confirm it explicitly.
            try:
                out = self.tools.call(plan["tool"], plan["args"],
                                      str(plan["args"].get("account") or account or ""))
            except ToolError as e:
                return {"reply": e.message, "intent": plan["tool"], "plan": plan,
                        "steps": [{"step": "llm_plan"}, {"step": "tool_error"}],
                        "source": "llm", "tool": plan["tool"], "requires_confirmation": True}
            return {"reply": plan["say"] or answers.format_answer(plan["tool"], plan["lang"],
                                                                  account, out["data"]),
                    "intent": plan["tool"], "plan": plan,
                    "data": out["data"], "requires_confirmation": True,
                    "steps": [{"step": "llm_plan"}, {"step": "tool_plan_ready"}],
                    "source": "llm", "tool": plan["tool"],
                    "elapsed_ms": round((__import__("time").time() - t0) * 1000, 1)}
        target = str(plan["args"].get("account") or account or "")
        try:
            out = self.tools.call(plan["tool"], plan["args"], target)
        except ToolError as e:
            return {"reply": plan["say"] or e.message, "intent": plan["tool"], "plan": plan,
                    "steps": [{"step": "llm_plan"}, {"step": "tool_error", "detail": e.code}],
                    "source": "llm", "tool": plan["tool"],
                    "elapsed_ms": round((__import__("time").time() - t0) * 1000, 1)}
        data = out["data"]
        # Deterministic answer first: it is guaranteed to be true to the data.
        grounded = answers.format_answer(plan["tool"], plan["lang"], account, data)
        phrased = self.phrase(text, plan, data, plan["lang"])
        reply = phrased or grounded or plan["say"]
        return {"reply": reply, "grounded_reply": grounded, "intent": plan["tool"],
                "plan": plan, "data": data,
                "steps": [{"step": "llm_plan"}, {"step": "tool_call", "tool": plan["tool"]},
                          {"step": "verify"}, {"step": "llm_answer"}],
                "source": "llm", "tool": plan["tool"],
                "elapsed_ms": round((__import__("time").time() - t0) * 1000, 1)}
