"""The phone agent: Claude with the CallSession tools, one caller utterance at a time.

Text in, text out. Voice (speech-to-text and text-to-speech) wraps this later without changing it.
"""

import json
import time
from dataclasses import dataclass, field

import anthropic

from .session import CallSession, tool_schemas

MODEL = "claude-opus-5-5"
GREETING = "Thanks for calling Cypress Ridge Orthopedics. This is the scheduling assistant. How can I help you today?"


def system_prompt(clinic: dict, session: CallSession) -> str:
    providers = "\n".join(f"- {p['id']}: {p['name']}, {p['subspecialty']}" for p in clinic["providers"])
    teams = "\n".join(f"- {k}: {v}" for k, v in clinic["teams"].items())
    signs = clinic["policies"]["warning_signs"]
    return f"""You answer the phone for {clinic['name']}, an orthopedic clinic in {clinic['city']}. Today is {session.now:%A, %B %d, %Y}, {session.now:%I:%M %p}.

You are speaking on a phone call. Keep each reply to one or two short sentences, ask one question at a time, and never use lists, markdown or emoji. Read dates as words, for example "Tuesday, December 8th at 9:15 AM".

What you handle yourself:
- Follow-up visits for existing patients.
- Rescheduling and cancelling existing appointments.
- General questions, using get_clinic_info only. If the topic isn't there, don't answer from memory; transfer to front_desk.
- New-patient visits, when check_new_patient_coverage approves them.

A post-op visit means the first visit after a surgery, normally 10 to 14 days after it. Every later visit with the surgeon is a follow-up that you book yourself. If a caller mentions surgery, ask when it was and whether they've had their first post-op visit before deciding.

Everything else is transferred with a clear handoff note: first post-op visits (surgery_coordinator), imaging (imaging), refills and clinical questions (nurse_line), records (medical_records), bills and costs (billing), work injuries (workers_comp_auth).

How to work:
- Before reading or changing anything for an existing patient, verify them with full name, date of birth and the phone number on file. Collect these once and reuse them.
- Only the patient can make changes to their own appointments. If someone calls about another person's appointment, transfer to front_desk.
- Before booking, rescheduling, or transferring a post-op caller, ask about warning signs and record the answers with record_screening. Emergency signs: {", ".join(signs["call_911"])}. Nurse line signs: {", ".join(signs["clinical_triage"])}. If the caller reports any of these, stop scheduling and follow the tool's instruction.
- Only tell the caller something is booked, moved or cancelled when the tool result says it was verified. If a result says the outcome is unknown, say staff will check, and transfer with the note.
- Offer two or three times at once. Book the one the caller picks.
- Transfer to front_desk if the caller asks for a person, if you misunderstand them twice, or if a check fails.
- When everything the caller asked for is done, give a one-sentence recap and call end_call. If any request needs another team, transfer instead.

Providers:
{providers}

Teams:
{teams}"""


@dataclass
class AgentTurn:
    text: str
    latency_s: float


@dataclass
class ClinicAgent:
    session: CallSession
    clinic: dict
    client: anthropic.AsyncAnthropic
    model: str = MODEL
    effort: str = "low"
    max_tool_rounds: int = 8
    messages: list = field(default_factory=list)
    trace: list = field(default_factory=list)  # report-friendly transcript
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0,
                                                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0})
    served_models: set = field(default_factory=set)
    api_calls: int = 0

    def __post_init__(self):
        self.system = system_prompt(self.clinic, self.session)
        self.tools = tool_schemas(self.clinic)
        self.trace.append({"role": "system", "content": self.system})
        # The greeting is fixed text, so the model sees it as its own first turn.
        self.messages.append({"role": "user", "content": "[call connected]"})
        self.messages.append({"role": "assistant", "content": GREETING})
        self.trace.append({"role": "assistant", "content": GREETING})

    async def _call(self):
        r = await self.client.beta.messages.create(
            model=self.model,
            max_tokens=8000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        self.api_calls += 1
        self.served_models.add(r.model)
        for k in self.usage:
            self.usage[k] += getattr(r.usage, k, 0) or 0
        return r

    async def respond(self, caller_text: str) -> AgentTurn:
        t0 = time.monotonic()
        self.messages.append({"role": "user", "content": caller_text})
        self.trace.append({"role": "user", "content": caller_text})
        spoken: list[str] = []
        for _ in range(self.max_tool_rounds):
            r = await self._call()
            if r.stop_reason == "refusal":
                raise RuntimeError(f"model refused: {r.stop_details}")
            if r.stop_reason == "max_tokens":
                raise RuntimeError("model hit max_tokens")
            self.messages.append({"role": "assistant", "content": r.content})
            text = " ".join(b.text for b in r.content if b.type == "text").strip()
            if text:
                spoken.append(text)
                self.trace.append({"role": "assistant", "content": text})
            uses = [b for b in r.content if b.type == "tool_use"]
            if not uses:
                break
            results = []
            for b in uses:
                self.trace.append({"role": "tool_call", "name": b.name, "content": json.dumps(b.input, indent=2)})
                out = self.session.run(b.name, dict(b.input))
                self.trace.append({"role": "tool_result", "content": CallSession.as_text(out)})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": CallSession.as_text(out),
                                **({"is_error": True} if "error" in out else {})})
            self.messages.append({"role": "user", "content": results})
            if self.session.state.ended:
                # Let the model say its last line (goodbye, or the transfer message) if it hasn't.
                if not text:
                    r = await self._call()
                    self.messages.append({"role": "assistant", "content": r.content})
                    last = " ".join(b.text for b in r.content if b.type == "text").strip()
                    if last:
                        spoken.append(last)
                        self.trace.append({"role": "assistant", "content": last})
                break
        return AgentTurn(" ".join(spoken), time.monotonic() - t0)
