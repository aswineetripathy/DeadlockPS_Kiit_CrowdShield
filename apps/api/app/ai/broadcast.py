"""
Multilingual broadcast generation (PRD §8.2).

The problem statement asks, verbatim, "what announcements should be made to
reduce panic?" — so the wording rules below are the feature, not decoration
around a translation call. A public-address announcement during a crowd
incident is one of the few moments where a sentence can injure people: name
the danger and you have told forty thousand people to move at once, in a
direction you did not choose.

Hence three constraints, enforced in the prompt and checked in
`review_draft()`:

1. **No alarming vocabulary below `urgent`.** "Stampede", "crush", "danger",
   "emergency" are not calming words made vivid; they are instructions to run.
2. **Always a specific action and a specific direction.** "Please be careful"
   moves nobody. "Move toward the Assembly Ground gate on your left" does.
3. **Landmarks, never zone codes, and short sentences.** The audience is
   standing in a crowd hearing this over a bad speaker in their second
   language.

Output is a validated object, not prose to parse (`messages.parse` with a
Pydantic schema): eight languages across three channels is exactly the shape
that goes wrong silently when you regex it out of a paragraph.
"""

from __future__ import annotations

import logging
from typing import Optional

from app.ai.client import AIClient
from app.config import Config
from app.schemas import BroadcastDraft
from app.twin import Twin

logger = logging.getLogger("crowdshield.ai")

LANGUAGE_NAMES = {
    "en": "English",
    "hi": "Hindi",
    "or": "Odia",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "kn": "Kannada",
}

#: Words that turn an announcement into an instruction to panic. Checked
#: against the English draft after generation — a model asked for eight
#: languages at low effort can drift, and this is cheap insurance on the one
#: language the operator approving it can definitely read.
ALARMING = ("stampede", "crush", "danger", "dangerous", "emergency", "panic", "trapped", "casualt")

SMS_LIMIT = 160

WRITING_RULES = """\
# Writing the announcement

You are writing what a public-address system will say to people standing in a
crowd, and what will arrive on their phones. Some of them are frightened. Most
are not reading English. All of them will act on what you say.

Rules, in order of importance:

1. **Give one specific action and one specific direction.** "Move toward the
   Assembly Ground gate on your left." Never "please be careful", never
   "avoid the area" without saying which way to go.
2. **Name landmarks, never zone codes.** "The East Corridor", "the prasad
   counter", "Gate 3" — never "Z05".
3. **No alarming words** — stampede, crush, danger, emergency, panic — unless
   the severity is `urgent`, and even then prefer the instruction to the
   diagnosis.
4. **Sentences under twelve words.** Two or three sentences total.
5. **Do not explain the risk model.** Nobody in the crowd needs a Crush Risk
   Score. They need to know where to walk.
6. **Same meaning in every language**, idiomatic in each — not a word-for-word
   rendering of the English. Use each language's own script.
7. `sms_short` must be under 160 characters including spaces. `pa_script` is
   for reading aloud: no punctuation that cannot be heard, and repeat the
   direction at the end.

Set `rationale` to one English sentence explaining the wording choice, for the
operator who has to approve this in about four seconds.
"""


def _language_list(cfg: Config, requested: Optional[list[str]]) -> list[str]:
    """Requested languages, or all configured ones. Sorted so a repeated
    request renders an identical prompt."""
    configured = list(cfg.ai.languages)
    if not requested:
        return sorted(configured)
    wanted = {code for code in requested if code in configured}
    return sorted(wanted) or sorted(configured)


def build_prompt(
    twin: Twin,
    cfg: Config,
    zone_ids: list[str],
    intent: str,
    severity: str,
    languages: Optional[list[str]] = None,
    situation: str = "",
) -> str:
    codes = _language_list(cfg, languages)
    names = ", ".join(f"{code} ({LANGUAGE_NAMES.get(code, code)})" for code in codes)
    places = ", ".join(twin.zone(z).name for z in zone_ids if z in twin.zones) or "the venue"
    return (
        f"{WRITING_RULES}\n\n"
        f"# This announcement\n\n"
        f"Audience: people currently in {places}.\n"
        f"Severity: {severity}.\n"
        f"What they should do: {intent}\n"
        f"{('Situation: ' + situation) if situation else ''}\n\n"
        f"Produce all three channels in exactly these languages: {names}.\n"
        f"Every one of `languages`, `sms_short` and `pa_script` must contain a "
        f"key for each of those codes and nothing else."
    )


async def generate(
    ai: AIClient,
    twin: Twin,
    cfg: Config,
    zone_ids: list[str],
    intent: str,
    severity: str,
    languages: Optional[list[str]] = None,
    situation: str = "",
) -> BroadcastDraft:
    """Generate a draft. Does not send anything — PRD §8.2 requires operator
    approval between generation and send, and `POST /v1/broadcast` is where
    that happens."""
    prompt = build_prompt(twin, cfg, zone_ids, intent, severity, languages, situation)
    draft = await ai.parse(prompt, BroadcastDraft, site="broadcast")
    for warning in review_draft(draft, _language_list(cfg, languages)):
        logger.warning("broadcast draft: %s", warning)
    return draft


def review_draft(draft: BroadcastDraft, expected: list[str]) -> list[str]:
    """Check a draft against the rules that matter, and return what is wrong.

    Warnings, not exceptions: an operator looking at a draft with a missing
    Tamil translation is better served by seeing it flagged than by seeing
    nothing at all while an error is logged somewhere. The one thing this
    cannot do is check the eight translations are *good* — see
    docs/AI_LAYER.md's limitations.
    """
    problems: list[str] = []
    for field in ("languages", "sms_short", "pa_script"):
        texts: dict[str, str] = getattr(draft, field)
        missing = sorted(set(expected) - set(texts))
        if missing:
            problems.append(f"{field} is missing {', '.join(missing)}")
        # A key can be present and still carry nothing. Live testing against a
        # free model produced `languages: {"en": "en", "hi": "hi", ...}` — the
        # schema satisfied, every language "present", and not one announcement
        # in it. That is worse than a missing key, because a missing key is
        # visibly missing; this reads as a filled-in draft until somebody looks.
        for code in sorted(set(expected) & set(texts)):
            text = texts[code].strip()
            if not text:
                problems.append(f"{field}[{code}] is empty")
            elif text.lower() == code.lower():
                problems.append(f"{field}[{code}] is the language code, not an announcement")

    english = draft.languages.get("en", "").lower()
    if draft.severity != "urgent":
        found = sorted({word for word in ALARMING if word in english})
        if found:
            problems.append(f"English text uses alarming wording at severity {draft.severity}: {', '.join(found)}")

    for code, text in sorted(draft.sms_short.items()):
        if len(text) > SMS_LIMIT:
            problems.append(f"sms_short[{code}] is {len(text)} characters, over the {SMS_LIMIT} limit")
    return problems
