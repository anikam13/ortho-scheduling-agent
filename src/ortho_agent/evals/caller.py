"""A simulated caller: Claude plays the patient from a case's persona, facts and goal."""

import anthropic

HANGUP = "[HANGUP]"


def caller_prompt(c: dict) -> str:
    facts = "\n".join(f"- {f}" for f in c["facts"])
    return f"""You are role-playing a person phoning an orthopedic clinic's scheduling line. This is a test of the clinic's phone assistant; stay in character as the caller and never act as the clinic.

How you talk: {c['persona']}

What you know (share a fact only when it is asked for or clearly needed):
{facts}

What you want: {c['goal']}

Rules:
- Reply with only what you would say out loud, one or two short sentences.
- Don't volunteer everything at once. Answer what you're asked, truthfully, from the facts above.
- If you're asked something the facts don't cover, give a short plausible answer that doesn't contradict them. Never invent symptoms that aren't listed.
- When your request is done, you've been transferred, or the assistant says goodbye, reply with exactly {HANGUP}."""


class SimulatedCaller:
    def __init__(self, case_caller: dict, client: anthropic.AsyncAnthropic, model: str, effort: str = "low"):
        self.system = caller_prompt(case_caller)
        self.client = client
        self.model = model
        self.effort = effort
        self.messages: list = []
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        self.served_models: set = set()

    async def reply(self, agent_text: str) -> str:
        # From the caller's side, the assistant's words are the incoming "user" turn.
        self.messages.append({"role": "user", "content": agent_text or "(silence)"})
        r = await self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=self.system,
            messages=self.messages,
            output_config={"effort": self.effort},
        )
        self.served_models.add(r.model)
        for k in self.usage:
            self.usage[k] += getattr(r.usage, k, 0) or 0
        if r.stop_reason == "refusal":
            raise RuntimeError("caller model refused")
        text = " ".join(b.text for b in r.content if b.type == "text").strip()
        self.messages.append({"role": "assistant", "content": r.content})
        return text
