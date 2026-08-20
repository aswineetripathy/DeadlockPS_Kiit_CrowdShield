import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api } from "../../lib/api";
import { useApp } from "../../lib/app-state";
import { Button, C, Card, Empty, Heading, Muted, Screen } from "../../lib/ui";
import type { StringKey } from "../../lib/i18n";
import type { Task, TaskStatus } from "../../lib/types";

/** The next state a marshal can move a task to, and what the button says.
 * The server enforces the same order forward-only (app/tasks.py); this is the
 * client half of the same contract, not a second opinion about it. */
const NEXT: Record<TaskStatus, { status: TaskStatus; key: StringKey } | null> = {
  issued: { status: "accepted", key: "task.accept" },
  accepted: { status: "en_route", key: "task.enRoute" },
  en_route: { status: "on_site", key: "task.onSite" },
  on_site: { status: "complete", key: "task.complete" },
  complete: null,
};

const URGENCY_COLOR: Record<string, string> = {
  routine: C.muted,
  urgent: C.warn,
  immediate: C.danger,
};

/** PRD §10.2's Tasks screen.
 *
 * Two lists, and the difference between them is the roster deviation
 * app/tasks.py documents: tasks addressed to *this* marshal, and tasks sitting
 * in this zone's queue with nobody assigned — the fan-out from an approved
 * intervention, which knew the zone and the instruction but not who would go.
 * A marshal claims one by tapping it, which is what turns an unassigned
 * dispatch into somebody's job.
 */
export default function TasksScreen() {
  const { t, marshalId, zoneId, twin, online } = useApp();
  const [mine, setMine] = useState<Task[]>([]);
  const [queue, setQueue] = useState<Task[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!marshalId) return;
    try {
      const assigned = await api.getTasks(marshalId);
      setMine(assigned);
      if (zoneId) {
        const zoneTasks = await api.getZoneTasks(zoneId);
        setQueue(zoneTasks.filter((task) => task.marshal_id === null && task.status !== "complete"));
      } else {
        setQueue([]);
      }
    } catch {
      // Keep whatever is on screen. A marshal mid-shift needs the last known
      // instruction more than they need an error message about the radio.
    }
  }, [marshalId, zoneId]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  async function advance(task: Task) {
    const next = NEXT[task.status];
    if (!next) return;
    setBusy(task.id);
    try {
      const updated = await api.setTaskStatus(task.id, next.status);
      setMine((tasks) => tasks.map((item) => (item.id === updated.id ? updated : item)));
    } catch {
      await load(); // the server refused it; show what it actually thinks
    } finally {
      setBusy(null);
    }
  }

  async function claim(task: Task) {
    setBusy(task.id);
    try {
      await api.claimTask(marshalId, {
        zone_id: task.zone_id,
        instruction: task.instruction,
        reason: task.reason,
        urgency: task.urgency,
      });
      await load();
    } finally {
      setBusy(null);
    }
  }

  const zoneName = (id: string) => twin?.zones.find((z) => z.id === id)?.name ?? id;
  const open = mine.filter((task) => task.status !== "complete");
  const done = mine.filter((task) => task.status === "complete");

  return (
    <Screen>
      {!online ? <Muted>{t("common.offline")}</Muted> : null}

      {open.length === 0 && queue.length === 0 ? <Empty label={t("task.none")} /> : null}

      {open.map((task) => {
        const next = NEXT[task.status];
        return (
          <Card key={task.id} style={[styles.task, { borderColor: URGENCY_COLOR[task.urgency] ?? C.line }]}>
            <Text style={[styles.urgency, { color: URGENCY_COLOR[task.urgency] ?? C.muted }]}>
              {task.urgency.toUpperCase()} · {zoneName(task.zone_id)}
            </Text>
            <Heading>{task.instruction}</Heading>
            {task.reason ? <Muted>{task.reason}</Muted> : null}
            <View style={styles.statusRow}>
              {(["issued", "accepted", "en_route", "on_site", "complete"] as TaskStatus[]).map((status) => (
                <View
                  key={status}
                  style={[
                    styles.pip,
                    reached(task.status, status) && { backgroundColor: C.accent },
                  ]}
                />
              ))}
            </View>
            {next ? (
              <Button
                label={t(next.key)}
                tone="primary"
                disabled={busy === task.id}
                onPress={() => advance(task)}
              />
            ) : null}
          </Card>
        );
      })}

      {queue.length > 0 ? (
        <>
          <Muted>{zoneId ? zoneName(zoneId) : ""}</Muted>
          {queue.map((task) => (
            <Card key={task.id} style={styles.unclaimed}>
              <Heading>{task.instruction}</Heading>
              {task.reason ? <Muted>{task.reason}</Muted> : null}
              <Button label={t("task.accept")} disabled={busy === task.id} onPress={() => claim(task)} />
            </Card>
          ))}
        </>
      ) : null}

      {done.length > 0 ? (
        <View style={styles.done}>
          {done.map((task) => (
            <Text key={task.id} style={styles.doneText}>
              ✓ {task.instruction}
            </Text>
          ))}
        </View>
      ) : null}
    </Screen>
  );
}

const ORDER: TaskStatus[] = ["issued", "accepted", "en_route", "on_site", "complete"];
function reached(current: TaskStatus, step: TaskStatus): boolean {
  return ORDER.indexOf(current) >= ORDER.indexOf(step);
}

const styles = StyleSheet.create({
  task: { borderWidth: 1, gap: 10 },
  unclaimed: { borderStyle: "dashed", borderWidth: 1, borderColor: C.line, gap: 10 },
  urgency: { fontSize: 12, fontWeight: "800", letterSpacing: 0.6 },
  statusRow: { flexDirection: "row", gap: 6 },
  pip: { flex: 1, height: 4, borderRadius: 2, backgroundColor: C.line },
  done: { gap: 6, paddingTop: 8 },
  doneText: { color: C.faint, fontSize: 13 },
});
