"""intent_router — entry-point conditional edge.

Checks for explicit escalation intent before retrieval so the user can
accept the offer in a refusal response without being refused again.
"""
from __future__ import annotations

import re

from src.agent.state import AgentState

# A human the user can ask for, such as "a human", "your support agent" or
# "a human representative". Always used after a verb of asking, so a question
# that only mentions one ("What does a sales representative earn?") is not a
# request.
_PERSON = (
    r"(?:(?:a|an|the|your|another|real|live|actual|human|support|customer|service|sales) )*"
    r"(?:human|person|someone|somebody|agent|representative|rep)\b"
)

_ESCALATION_REQUEST = re.compile(
    r"\b(?:"
    rf"(?:speak|talk|chat) (?:to|with) {_PERSON}"
    rf"|(?:connect|transfer) me (?:to|with) {_PERSON}"
    rf"|put me through to {_PERSON}"
    # Ends the sentence, or says what for: not "I need an agent license".
    rf"|(?:get me|i want|i need|i(?: would|'d) like) {_PERSON}"
    r"(?=$|,? please| to (?:help|speak|talk|call|contact))"
    r"|(?:human|person|someone|agent|representative) (?:(?:that|who) )?i can "
    r"(?:speak|talk) (?:to|with)"
    # A named team counts only when the user says they want it: "I need to
    # talk to HR directly", but not "Can I talk to my manager directly?",
    # which is a question about policy.
    r"|(?:i (?:need|want|would like)|i'd like|let me|please let me) (?:to )?"
    r"(?:speak|talk) (?:to|with) .{1,25} directly"
    r")",
    re.IGNORECASE,
)

# The whole message names a human: "agent", "human agent please".
_BARE_REQUEST = re.compile(rf"(?:{_PERSON}|connect me)(?:,? please)?", re.IGNORECASE)

# A sentence that opens this way asks for information, even if it mentions
# talking to someone: "When should I talk to someone about an incident?"
_INFORMATION_QUESTION = re.compile(r"(?:what|when|why|which|who|should)\b", re.IGNORECASE)

_DECLINES = re.compile(r"\b(?:don't|do not|didn't|never) (?:want|need|wish)\b", re.IGNORECASE)

_ACCEPTS_OFFER = re.compile(
    r"(?:yes|yeah|yep|sure|ok|okay)(?:,? (?:please|please do|connect me|go ahead))?"
    r"|please|please do|connect me|go ahead",
    re.IGNORECASE,
)

# Part of the refusal message in nodes/refuse.py.
_OFFER = "connect you with a support agent"


def _last_assistant_message(transcript: str) -> str:
    """The latest assistant reply in a "User: …\\nAssistant: …\\n" transcript, or ""."""
    parts = re.split(r"^Assistant: ", transcript, flags=re.MULTILINE)
    if len(parts) == 1:
        return ""
    return re.split(r"^User: ", parts[-1], maxsplit=1, flags=re.MULTILINE)[0]


def _is_escalation_request(query: str) -> bool:
    # Sentence by sentence, so "When do you open? I want to speak to a human."
    # is still a request.
    for sentence in re.split(r"[.?!\n]+", query):
        sentence = sentence.strip()
        if _BARE_REQUEST.fullmatch(sentence):
            return True
        if _INFORMATION_QUESTION.match(sentence) or _DECLINES.search(sentence):
            continue
        if _ESCALATION_REQUEST.search(sentence):
            return True
    return False


def route_intent(state: AgentState) -> str:
    """Return 'escalate' if the query is an explicit escalation request, else 'retrieve'."""
    query = state.get("query", "").strip().replace("\u2019", "'")

    # A short "yes" accepts the offer only if the last reply made it. An offer
    # further back must not count: the "yes" then answers something else.
    if _ACCEPTS_OFFER.fullmatch(query.rstrip(".! ")) and _OFFER in _last_assistant_message(
        state.get("transcript", "")
    ):
        return "escalate"

    return "escalate" if _is_escalation_request(query) else "retrieve"
