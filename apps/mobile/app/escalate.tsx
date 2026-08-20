import { ReportForm } from "../components/report-form";

/** PRD §10.2's Escalate.
 *
 * A modal rather than a fourth tab, because escalating is something a marshal
 * does *while looking at their zone brief*, not a place they navigate to.
 *
 * The shared form sets `reported_by_role` from the app's current role, so a
 * marshal's report reaches `POST /v1/incidents` marked as one. What the server
 * does with that is promote the *incident record* — a cluster touched by a
 * marshal is marked marshal-verified, outranking a citizen-only one
 * (`app/incidents.py`). It does **not** currently carry extra weight in
 * fusion: the manual observation's jostle fraction comes from corroboration
 * count alone, and §10.2's "weighted higher ... in fusion" is not implemented.
 * Saying so here beats letting the screen imply otherwise.
 */
export default function EscalateScreen() {
  return <ReportForm />;
}
