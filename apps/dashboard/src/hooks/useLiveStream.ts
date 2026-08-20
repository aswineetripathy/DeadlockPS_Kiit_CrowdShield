import { useEffect, useRef, useState } from "react";
import type { Alert, RecommendationSet, SimMessage, StreamMessage, ZoneState } from "../types";

export type ConnectionStatus = "connecting" | "open" | "closed";

export interface FeedEntry {
  id: string;
  ts: string;
  kind: "alert_opened" | "alert_closed" | "action" | "broadcast" | "task";
  zoneId: string;
  text: string;
}

const RECONNECT_DELAY_MS = 1500;
const FEED_MAX_ENTRIES = 100;

/** Owns the WS /v1/stream connection: keeps the latest ZoneState per zone,
 * the open alerts, a rolling feed of alert open/close events (PRD §9.1's
 * Live Feed, task 4.6 — incident reports are the feed's other half, merged
 * in by the caller from `GET /v1/incidents` since they arrive over REST,
 * not this socket), and the latest sim status. Reconnects on drop.
 * PRD §11.4. */
export function useLiveStream() {
  const [zones, setZones] = useState<Record<string, ZoneState>>({});
  const [alerts, setAlerts] = useState<Record<string, Alert>>({});
  const [recommendations, setRecommendations] = useState<Record<string, RecommendationSet>>({});
  const [actionSeq, setActionSeq] = useState(0);
  const [incidentSeq, setIncidentSeq] = useState(0);
  const [feed, setFeed] = useState<FeedEntry[]>([]);
  const [sim, setSim] = useState<SimMessage | null>(null);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const lastTMinRef = useRef<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout>;

    function pushFeed(entry: FeedEntry) {
      setFeed((prev) => (prev.some((e) => e.id === entry.id) ? prev : [entry, ...prev].slice(0, FEED_MAX_ENTRIES)));
    }

    function connect() {
      if (cancelled) return;
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/v1/stream`);
      wsRef.current = ws;
      setStatus("connecting");

      // The server primes each new connection with the current picture, so a
      // reconnect must not merge stale alerts into the fresh set.
      ws.onopen = () => {
        setAlerts({});
        setRecommendations({});
        setStatus("open");
      };
      ws.onmessage = (ev) => {
        const msg: StreamMessage = JSON.parse(ev.data);
        if (msg.type === "tick") {
          setZones((prev) => {
            const next = { ...prev };
            for (const z of msg.zones) next[z.zone_id] = z;
            return next;
          });
        } else if (msg.type === "alert") {
          setAlerts((prev) => {
            const next = { ...prev };
            // A closed alert leaves the board; the server keeps the record.
            if (msg.event === "closed") delete next[msg.alert.id];
            else next[msg.alert.id] = msg.alert;
            return next;
          });
          if (msg.event === "opened" || msg.event === "closed") {
            const a = msg.alert;
            const entry: FeedEntry = {
              id: `${a.id}-${msg.event}-${msg.ts}`,
              ts: msg.ts,
              kind: msg.event === "opened" ? "alert_opened" : "alert_closed",
              zoneId: a.zone_id,
              text:
                msg.event === "opened"
                  ? `${a.zone_id} raised to ${a.level.toUpperCase()} · CRS ${Math.round(a.crs)} (${a.basis})`
                  : `${a.zone_id} cleared`,
            };
            pushFeed(entry);
          }
        } else if (msg.type === "recommendation") {
          const { type: _t, ts, ...set } = msg;
          setRecommendations((prev) => ({ ...prev, [msg.zone_id]: { ...set, generated_at: ts } }));
        } else if (msg.type === "action") {
          // The record's `actual` curve fills in over the following minutes,
          // so the message is a signal to re-read rather than the whole
          // truth — see CommandView's poll.
          setActionSeq((n) => n + 1);
          pushFeed({
            id: `action-${msg.action.id}`,
            ts: msg.ts,
            kind: "action",
            zoneId: msg.action.zone_id,
            text: `${msg.action.approved_by} approved · ${msg.action.actions.map((a) => a.label).join(" + ")}`,
          });
        } else if (msg.type === "broadcast") {
          pushFeed({
            id: `broadcast-${msg.broadcast.id}`,
            ts: msg.ts,
            kind: "broadcast",
            zoneId: msg.broadcast.zone_ids[0],
            text: `Broadcast to ${msg.broadcast.zone_ids.join(", ")} · ~${msg.broadcast.recipients_est.toLocaleString()} devices`,
          });
        } else if (msg.type === "incident") {
          // A signal to re-read, not the row itself: the feed and the
          // Incidents view both render the *list*, and merging a pushed
          // report into a polled one is how it ends up on screen twice.
          setIncidentSeq((n) => n + 1);
        } else if (msg.type === "task") {
          pushFeed({
            id: `task-${msg.task.id}-${msg.task.status}`,
            ts: msg.ts,
            kind: "task",
            zoneId: msg.task.zone_id,
            text: `Task ${msg.event === "dispatched" ? "dispatched" : msg.task.status} · ${msg.task.zone_id} · ${msg.task.instruction}`,
          });
        } else if (msg.type === "sim") {
          // A seek or reset can move t_min backward without a socket
          // reconnect (same connection, new timeline) — the feed log is a
          // history of a specific replay, so a rewind starts it fresh
          // rather than mixing entries from a discarded rehearsal take.
          if (lastTMinRef.current !== null && msg.t_min < lastTMinRef.current - 1e-6) {
            setFeed([]);
            // A rewind un-does every approved intervention (the server resets
            // the twin with the timeline), so the options computed against the
            // discarded one are stale too.
            setRecommendations({});
            setActionSeq((n) => n + 1);
          }
          lastTMinRef.current = msg.t_min;
          setSim(msg);
        }
      };
      ws.onclose = () => {
        setStatus("closed");
        if (!cancelled) reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
      };
      ws.onerror = () => ws.close();
    }

    connect();
    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, []);

  const activeAlerts = Object.values(alerts).sort((a, b) => b.crs - a.crs);
  // `actionSeq` is a change counter, not data: it ticks whenever the set of
  // applied interventions may have moved, so a consumer can re-read them.
  return { zones, alerts: activeAlerts, recommendations, actionSeq, incidentSeq, feed, sim, status };
}
