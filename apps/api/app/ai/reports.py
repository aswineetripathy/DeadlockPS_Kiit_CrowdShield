"""
Incident normalisation, and the after-action report (PRD §8.3, §8.4).

## Normalisation (§8.3)

Citizen reports arrive as free text, in eight languages, from people who are
frightened and typing one-handed. Twelve of them saying "barricade broke near
the prasad counter" are one incident with a corroboration count of twelve, not
twelve incidents — and that count is itself a signal, which is why a
corroborated cluster reaches the risk engine as a `manual`-modality
observation (see `app/incidents.py`).

Collapsing them needs a *dedup key*: a short slug for what is being reported,
stable across languages and phrasings. That is what the model produces here,
along with a corrected category and severity — a citizen tapping "other"
because they are in a hurry should not defeat the clustering.

**There is a baseline, and it is labelled.** With no credentials configured,
`heuristic()` derives a key from zone and self-selected category. That still
collapses "twelve people tapped *barricade* in the East Corridor" into one
incident. What it cannot do is notice that "fence is down" and "बैरिकेड टूट
गया" are the same event reported in two languages. Every `NormalisedReport`
carries `source`, and the UI shows it, because "AI-clustered" and "grouped by
dropdown" are different claims.

## After-action report (§8.4)

A document for a district administration: what happened, what the sensors saw,
what was decided, and — the part no other system can write — whether the
predictions were right, computed from the predicted-versus-actual curve every
approved intervention already carries. Streamed, because it is long.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from app.ai.client import AIClient
from app.schemas import IncidentCreate, NormalisedReport

NORMALISE_RULES = """\
# Normalising a crowd-safety report

You are turning one short report from a member of the public or a field
marshal into a structured record. The text may be in any Indian language, may
be misspelt, and may be panicked.

- `category` — what is actually being reported, not what the reporter tapped.
  A report saying the barricade is down is `barricade` even if it arrived
  tagged `other`.
- `severity` — `urgent` only for something happening now that endangers
  people; `advisory` for a developing problem; `info` for everything else.
- `dedup_key` — a short lowercase slug for *what event this is*, so that two
  reports of the same thing collide and two reports of different things do
  not. Include the thing and where, not the reporter's wording:
  `barricade-down-east-corridor`, not `fence-broke` or `barricade`. Same key
  for the same event across languages.
- `entities` — landmarks, gates or objects named in the text, in English.
- `summary_en` — one short English sentence, for an operator who does not read
  the original language.

Report nothing you were not told. If the text is empty, work from the category
and zone alone.
"""

_SLUG = re.compile(r"[^a-z0-9]+")


def heuristic(body: IncidentCreate, zone_name: str) -> NormalisedReport:
    """The no-AI baseline: cluster by zone and self-selected category.

    Blunt, honest, and enough to demonstrate corroboration counts. Marshal
    reports are treated as more serious than citizen reports of the same
    category, which is the one judgement available without reading the text —
    PRD §10.2 calls a marshal report "verified on-ground" and weights it
    higher in fusion.
    """
    severity = "urgent" if body.category == "crowd_surge" else "advisory"
    if body.reported_by_role == "marshal" and body.category in ("crowd_surge", "barricade"):
        severity = "urgent"
    if body.category in ("lost_person", "other"):
        severity = "info"
    return NormalisedReport(
        category=body.category,
        severity=severity,  # type: ignore[arg-type]
        dedup_key=f"{body.category}-{_slug(zone_name)}",
        entities=[zone_name],
        summary_en=body.raw_text[:160],
        source="heuristic",
    )


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")


async def normalise(ai: AIClient, body: IncidentCreate, zone_name: str) -> NormalisedReport:
    """Normalise one report, falling back to the heuristic on any failure.

    A report must never be lost because the AI layer was unreachable — the
    fallback is why `POST /v1/incidents` has no dependency on credentials
    being configured.
    """
    if not ai.available:
        return heuristic(body, zone_name)
    prompt = (
        f"{NORMALISE_RULES}\n\n"
        f"# The report\n\n"
        f"Zone: {zone_name}\n"
        f"Reported by: {body.reported_by_role}\n"
        f"Category the reporter selected: {body.category}\n"
        f"Language tag: {body.lang}\n"
        f"Text: {body.raw_text or '(none)'}"
    )
    try:
        result = await ai.parse(prompt, NormalisedReport, site="incident")
    except Exception:  # noqa: BLE001 - a degraded cluster beats a dropped report
        return heuristic(body, zone_name)
    return result.model_copy(update={"source": "ai", "dedup_key": _slug(result.dedup_key)})


# ---------------------------------------------------------------------------
# After-action report (PRD §8.4)
# ---------------------------------------------------------------------------

REPORT_RULES = """\
# Writing an after-action report

You are writing for a district administration reviewing a public event, and
possibly for an inquiry. Be exact, be brief, and do not flatter the system.

Structure, in this order, as GitHub-flavoured Markdown starting at `##`:

1. **Summary** — three or four sentences. What happened, what was done, how it
   ended.
2. **Timeline** — a table of the moments that mattered, in scenario time.
3. **What the sensors saw** — which lanes were reporting, what corroborated
   what, where confidence was low.
4. **Decisions taken** — each approved intervention: what, by whom, when, and
   why it was ranked where it was.
5. **Predicted versus actual** — the heart of it. For each intervention,
   compare the predicted peak Crush Risk Score with the observed one and say
   plainly whether the model was right. Where it was not, say by how much and
   offer the likeliest reason.
6. **Recommendations** — for the venue and for future events. Concrete and
   few. Distinguish what the data supports from what is judgement.

Rules: use only the figures in the data below — do not compute new ones, do
not round to make a point, and do not describe anything the data does not
show. Where a number is missing, say it is missing. Estimated effect
coefficients are estimates; say so wherever you quote one. No congratulation:
if an intervention was approved after the risk had already peaked, that is
what the report says.
"""


def build_report_prompt(subject: str, data: dict[str, Any]) -> str:
    import json

    return (
        f"{REPORT_RULES}\n\n"
        f"# Subject\n\n{subject}\n\n"
        f"# The record\n\n"
        f"```json\n{json.dumps(data, indent=1, sort_keys=True, default=str)}\n```"
    )


async def stream_report(ai: AIClient, subject: str, data: dict[str, Any]):
    """Yield the report as it is written. `stream_text` is not a nicety at
    32k tokens — a non-streaming request that long is a good way to find the
    SDK's HTTP timeout."""
    async for chunk in ai.stream_text(build_report_prompt(subject, data), site="report"):
        yield chunk


def report_title(subject: str, data: dict[str, Any]) -> str:
    if subject == "event":
        return f"After-action report — {data.get('scenario', 'event')}"
    zone: Optional[str] = data.get("zone_name") or data.get("zone_id")
    return f"After-action report — {zone or subject}"
