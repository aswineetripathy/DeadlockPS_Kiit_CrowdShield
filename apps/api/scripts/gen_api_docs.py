"""
Generates docs/API.md from the FastAPI app's own OpenAPI schema.

Written as a generator rather than a hand-kept document for one reason: an API
reference that is edited by hand starts drifting the day after it is written,
and a reference nobody trusts is worse than none. This one is derived from the
same `app` object uvicorn serves, so it cannot describe a route that does not
exist or miss one that does.

    python scripts/gen_api_docs.py          # writes ../../docs/API.md
    python scripts/gen_api_docs.py --check  # non-zero exit if it is stale

The WebSocket surface is not in OpenAPI — FastAPI does not describe WS routes —
so §3 of the output is assembled from the message models in `app/schemas.py`,
which is still derivation rather than prose.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402
from app import schemas  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT = REPO_ROOT / "docs" / "API.md"

#: Route groups, in the order a reader meets the system rather than
#: alphabetically. The first pattern that matches a path wins.
GROUPS: list[tuple[str, str, str]] = [
    (r"^/healthz", "Health", "Is the server up, and which venue is loaded."),
    (r"^/v1/twin|^/v1/state|^/v1/zones/[^/]+$|^/v1/zones/[^/]+/(history|forecast)",
     "Twin & state", "The venue graph and its live per-zone state. Everything else is derived from these."),
    (r"^/v1/(observations|mesh)", "Ingest",
     "The single door every sensing lane comes through, plus Lane A's pre-aggregation door."),
    (r"^/v1/privacy", "Privacy", "Live evidence of what the privacy gate is doing this moment."),
    (r"^/v1/alerts", "Alerts", "Corroboration-gated findings, and their lifecycle."),
    (r"^/v1/incidents", "Incidents", "Citizen and marshal reports, clustered and normalised."),
    (r"^/v1/interventions", "Interventions",
     "The counterfactual engine: what could be done, what each option would do, and doing it."),
    (r"^/v1/routes", "Routing", "Risk-weighted paths out, with the shortest path alongside for comparison."),
    (r"^/v1/(tasks|marshals)|^/v1/zones/[^/]+/brief$", "Marshals & tasks",
     "The roster, the zone brief, and task dispatch."),
    (r"^/v1/(ai|copilot|broadcast)", "AI layer",
     "Copilot, multilingual broadcast, and the status endpoint that says what is configured."),
    (r"^/v1/reports", "Reports", "Incident summaries and after-action reports."),
    (r"^/v1/audit", "Audit", "The hash-chained ledger and its verifier."),
    (r"^/v1/sim", "Simulator", "Playback control over the scripted scenario — the demo's transport bar."),
]


def group_of(path: str) -> tuple[int, str, str]:
    for i, (pattern, name, blurb) in enumerate(GROUPS):
        if re.match(pattern, path):
            return i, name, blurb
    return len(GROUPS), "Other", ""


def ref_name(schema: dict[str, Any] | None) -> str | None:
    """The model name behind a $ref, including one level of array nesting."""
    if not schema:
        return None
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if schema.get("type") == "array":
        inner = ref_name(schema.get("items"))
        return f"{inner}[]" if inner else None
    for key in ("anyOf", "oneOf", "allOf"):
        for option in schema.get(key, []):
            name = ref_name(option)
            if name:
                return name
    return None


def first_sentence(text: str) -> str:
    """One line of the docstring, with newlines flattened. The full prose lives
    in the source; this is a reference, not a copy of it."""
    text = " ".join((text or "").split())
    if not text:
        return ""
    match = re.search(r"^(.{0,200}?[.!?])(\s|$)", text)
    return match.group(1) if match else (text[:200] + ("…" if len(text) > 200 else ""))


def render() -> str:
    spec = app.openapi()
    paths: dict[str, Any] = spec["paths"]

    rows: list[tuple[int, str, str, str, dict[str, Any]]] = []
    for path, operations in paths.items():
        order, name, _ = group_of(path)
        for method, op in operations.items():
            if method.lower() not in {"get", "post", "patch", "put", "delete"}:
                continue
            rows.append((order, name, path, method.upper(), op))
    rows.sort(key=lambda r: (r[0], r[2], r[3]))

    endpoint_count = len(rows)
    path_count = len(paths)

    out: list[str] = []
    add = out.append

    add("# CrowdShield — API reference")
    add("")
    add("> **Generated** by `apps/api/scripts/gen_api_docs.py` from the FastAPI")
    add("> app's own OpenAPI schema. Do not edit by hand — run the script.")
    add("> A live server also serves the interactive version at `/docs`, and the")
    add("> raw schema at `/openapi.json`.")
    add("")
    add(f"{endpoint_count} endpoints across {path_count} paths, plus one WebSocket (§3).")
    add("")
    add("Base URL in development: `http://localhost:8000`. There is no")
    add("authentication — PRD §2.3 puts auth and RBAC explicitly out of scope for")
    add("the demo, and `docs/PRIVACY_AND_COMPLIANCE.md` §7 names that as a")
    add("deployment blocker rather than pretending otherwise.")
    add("")
    add("---")
    add("")

    # -- Contents ----------------------------------------------------------
    add("## 1. Contents")
    add("")
    seen: set[str] = set()
    for order, name, *_ in rows:
        if name not in seen:
            seen.add(name)
            anchor = name.lower().replace(" & ", "--").replace(" ", "-")
            add(f"- [{name}](#{anchor})")
    add("- [WebSocket `/v1/stream`](#3-websocket-v1stream)")
    add("- [Core models](#4-core-models)")
    add("")
    add("---")
    add("")

    # -- Endpoints ---------------------------------------------------------
    add("## 2. Endpoints")
    add("")
    current = None
    for order, name, path, method, op in rows:
        if name != current:
            current = name
            _, _, blurb = GROUPS[order] if order < len(GROUPS) else (None, None, "")
            add(f"### {name}")
            add("")
            if blurb:
                add(f"*{blurb}*")
                add("")

        add(f"#### `{method} {path}`")
        add("")
        summary = first_sentence(op.get("description") or "") or op.get("summary", "")
        if summary:
            add(summary)
            add("")

        params = op.get("parameters") or []
        if params:
            add("| Parameter | In | Required | Type | Default |")
            add("|---|---|---|---|---|")
            for p in params:
                s = p.get("schema", {})
                typ = s.get("type") or ref_name(s) or "—"
                default = s.get("default")
                add(
                    f"| `{p['name']}` | {p.get('in','')} | "
                    f"{'yes' if p.get('required') else 'no'} | {typ} | "
                    f"{'`' + str(default) + '`' if default is not None else '—'} |"
                )
            add("")

        body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        body_model = ref_name(body)
        if body_model:
            add(f"**Body:** [`{body_model}`](#4-core-models)")
            add("")

        codes = []
        for code, resp in sorted((op.get("responses") or {}).items()):
            model = ref_name(
                (resp.get("content") or {}).get("application/json", {}).get("schema")
            )
            codes.append(f"`{code}`" + (f" → `{model}`" if model else ""))
        if codes:
            add("**Responses:** " + " · ".join(codes))
            add("")

    # -- WebSocket ---------------------------------------------------------
    add("---")
    add("")
    add("## 3. WebSocket `/v1/stream`")
    add("")
    add("One connection carries everything. FastAPI does not describe WebSocket")
    add("routes in OpenAPI, so this section is derived from the message models in")
    add("`app/schemas.py` instead — the `type` field is the discriminator.")
    add("")
    add("| `type` | Model | Emitted when |")
    add("|---|---|---|")
    ws_when = {
        "tick": "Every simulator tick — the full list of `ZoneState`",
        "alert": "An alert opens, materially changes, or closes",
        "incident": "A citizen or marshal report is filed or its status changes",
        "action": "An intervention is applied",
        "recommendation": "A counterfactual sweep finishes for a zone",
        "broadcast": "A multilingual broadcast is approved and sent",
        "task": "A marshal task is issued or transitions",
        "sim": "Playback state changes — start, pause, seek, speed, reset",
    }
    for model_name in dir(schemas):
        model = getattr(schemas, model_name)
        if not (isinstance(model, type) and model_name.endswith("Message")):
            continue
        field = getattr(model, "model_fields", {}).get("type")
        if field is None:
            continue
        literal = re.search(r"'([a-z_]+)'", str(field.annotation))
        if not literal:
            continue
        key = literal.group(1)
        add(f"| `{key}` | `{model_name}` | {ws_when.get(key, '—')} |")
    add("")

    # -- Core models -------------------------------------------------------
    add("---")
    add("")
    add("## 4. Core models")
    add("")
    add("The three that carry the system. Full definitions — every model, every")
    add("field, every constraint — are in `apps/api/app/schemas.py`, which is the")
    add("source of truth both frontends mirror by hand.")
    add("")
    add("Every inbound model is `extra=\"forbid\"`: a payload carrying a field the")
    add("schema does not define is **rejected with 422**, not silently ignored.")
    add("That is what makes the privacy claim in")
    add("`docs/PRIVACY_AND_COMPLIANCE.md` §3.1 checkable rather than aspirational.")
    add("")
    for model_name, why in [
        ("Observation", "The universal sensing contract. All three lanes emit this, and nothing downstream knows which lane produced it. It has no field a coordinate, a device id, a face or an image could live in."),
        ("ZoneState", "One zone at one instant: the physical state vector, pressure, CRS with its `drivers` decomposition summing to 1.0, TTC, confidence, `modalities_agree` and `sources`."),
        ("Alert", "An open finding, raised either by what a zone *is* (`basis=\"observed\"`) or by what the twin says it will *become* (`basis=\"forecast\"`). The forecast path is where the lead time comes from."),
    ]:
        model = getattr(schemas, model_name, None)
        if model is None:
            continue
        add(f"### `{model_name}`")
        add("")
        add(why)
        add("")
        add("| Field | Type |")
        add("|---|---|")
        for fname, f in model.model_fields.items():
            annotation = re.sub(r"<class '([^']+)'>", r"\1", str(f.annotation))
            annotation = annotation.replace("typing.", "").replace("app.schemas.", "")
            add(f"| `{fname}` | `{annotation}` |")
        add("")

    add("---")
    add("")
    add("*Regenerate with `python apps/api/scripts/gen_api_docs.py`.*")
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="exit non-zero if docs/API.md is stale")
    args = parser.parse_args()

    rendered = render()
    if args.check:
        current = OUT.read_text() if OUT.exists() else ""
        if current != rendered:
            print(f"{OUT} is stale — run: python {Path(__file__).name}", file=sys.stderr)
            return 1
        print(f"{OUT} is up to date")
        return 0

    OUT.write_text(rendered)
    print(f"wrote {OUT} ({len(rendered.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
