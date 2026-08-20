import { useEffect, useRef, useState } from "react";
import type { Alert, SimMessage, StreamMessage, ZoneState } from "../types";

export type ConnectionStatus = "connecting" | "open" | "closed";

export interface FeedEntry {
  id: string;
  ts: string;
  kind: "alert_opened" | "alert_closed";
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
  const [feed, setFeed] = useState<FeedEntry[]>([]);
  const [sim, setSim] = useState<SimMessage | null>(null);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const lastTMinRef = useRef<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout>;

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
            setFeed((prev) => [entry, ...prev].slice(0, FEED_MAX_ENTRIES));
          }
        } else if (msg.type === "sim") {
          // A seek or reset can move t_min backward without a socket
          // reconnect (same connection, new timeline) — the feed log is a
          // history of a specific replay, so a rewind starts it fresh
          // rather than mixing entries from a discarded rehearsal take.
          if (lastTMinRef.current !== null && msg.t_min < lastTMinRef.current - 1e-6) {
            setFeed([]);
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
  return { zones, alerts: activeAlerts, feed, sim, status };
}
