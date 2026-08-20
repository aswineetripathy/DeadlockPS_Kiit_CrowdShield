export type View = "command" | "analytics" | "incidents" | "reports" | "audit" | "privacy";

const TABS: { id: View; label: string }[] = [
  { id: "command", label: "Command" },
  { id: "analytics", label: "Analytics" },
  { id: "incidents", label: "Incidents" },
  { id: "reports", label: "Reports" },
  { id: "audit", label: "Audit" },
  { id: "privacy", label: "Privacy" },
];

/** PRD §9.2's view switcher. Command is the only screen an operator needs
 * during a live event (§9.1); the rest are progressive disclosure — pre/
 * post-event tooling and governance, one click away, never blocking the map
 * (§9.3 principle 5). Twin/What-if isn't listed here: it needs the
 * intervention engine (Phase 5), which doesn't exist yet — adding the tab
 * ahead of what it would do is worse than not having it. */
export function NavTabs({ view, onChange }: { view: View; onChange: (v: View) => void }) {
  return (
    <nav className="flex items-center gap-1 border-b border-white/10 bg-[#0e141b] px-4 py-1.5">
      {TABS.map((tab) => (
        <button
          key={tab.id}
          onClick={() => onChange(tab.id)}
          aria-current={view === tab.id ? "page" : undefined}
          className={`rounded px-3 py-1.5 text-[13px] font-medium transition ${
            view === tab.id ? "bg-white/10 text-white" : "text-white/50 hover:bg-white/5 hover:text-white/80"
          }`}
        >
          {tab.label}
        </button>
      ))}
    </nav>
  );
}
