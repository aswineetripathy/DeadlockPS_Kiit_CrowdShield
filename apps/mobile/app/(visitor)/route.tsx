import { useLocalSearchParams } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { VenueMap, zoneCentroids } from "../../components/venue-map";
import { API_BASE_URL, ApiError, api } from "../../lib/api";
import { useApp } from "../../lib/app-state";
import { CACHE_KEYS, cacheGet, cachePut } from "../../lib/db";
import { LEVEL_COLOR } from "../../lib/risk";
import { Body, Button, C, Card, Heading, Loading, Muted, Screen } from "../../lib/ui";
import type { RiskLevel, SafeRoute, TwinVenue } from "../../lib/types";

/** Why there is no route on screen. `blocked` is the venue's answer; anything
 * else is this phone's, and the screen must not present the second as the
 * first. */
type Failure = "blocked" | "unchecked";

/** PRD §10.1's Safe Route, and §10.3's reason for existing.
 *
 * Three things have to be true at once here, and the third is the hard one:
 *
 *  1. the route is the *risk-weighted* one, not the shortest — that is the
 *     whole claim (PRD §4.4);
 *  2. the screen says **why** it is not the shortest, because "trust me" is
 *     not a thing to say to someone deciding which way to run; and
 *  3. it still shows a route with no network, from cache, with an honest
 *     label saying the venue may have changed since.
 *
 * The cached route is the server's own last answer for this origin rather
 * than something the phone re-derives from geometry. The phone has the twin
 * cached, so it *could* compute a shortest path — but it has no risk scores
 * offline, and a shortest path presented on a screen headed "safest way out"
 * would be a lie told at the worst possible moment.
 */
export default function RouteScreen() {
  const { t, twin, zoneId, online } = useApp();
  const params = useLocalSearchParams<{ from?: string }>();
  const origin = params.from ?? zoneId;

  const [route, setRoute] = useState<SafeRoute | null>(null);
  const [fromCache, setFromCache] = useState(false);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);

  const load = useCallback(async () => {
    if (!origin) return;
    setLoading(true);
    // Cache first, so something is on screen while the request is in flight.
    const cached = await cacheGet<SafeRoute>(CACHE_KEYS.route(origin));
    if (cached) {
      setRoute(cached.value);
      setFromCache(true);
    }
    try {
      const fresh = await api.getSafeRoute(origin, "EXIT");
      setRoute(fresh);
      setFromCache(false);
      setFailure(null);
      await cachePut(CACHE_KEYS.route(origin), fresh);
    } catch (error) {
      // **Why this catch is no longer empty.** Whatever came out of the cache
      // still stays on screen labelled as saved — but when there is nothing
      // cached, the screen has to say something, and it used to say "No route
      // available right now" whatever had happened.
      //
      // Only one of the two causes justifies that sentence. A 409 is the
      // routing engine reporting, from live twin state, that every way out of
      // this zone is shut — true, and worth saying plainly. Anything else is
      // this phone not having got an answer, and telling someone in a crowd
      // that there is no way out because their signal dropped is the same
      // class of mistake as showing them a shortest path under a heading that
      // says "safest".
      setFailure(error instanceof ApiError && error.status === 409 ? "blocked" : "unchecked");
    } finally {
      setLoading(false);
    }
  }, [origin]);

  useEffect(() => {
    load();
  }, [load]);

  if (!origin) {
    return (
      <Screen>
        <Card>
          <Body>{t("home.locating")}</Body>
        </Card>
      </Screen>
    );
  }

  if (!route) {
    const unchecked = failure !== "blocked";
    return (
      <Screen scroll={false}>
        {loading ? <Loading /> : null}
        {!loading ? (
          <View style={styles.centre}>
            <Text style={styles.emptyText}>{t(unchecked ? "route.unchecked" : "route.none")}</Text>
            {/* The host it could not reach. Same reasoning as the staleness
                banner in lib/ui.tsx: on a venue network the answer is usually
                the wrong address, not no signal, and "no connection" on its
                own is a dead end for whoever has to fix it. */}
            {unchecked ? <Text style={styles.host}>{API_BASE_URL}</Text> : null}
            <Button label={t("common.retry")} onPress={load} />
          </View>
        ) : null}
      </Screen>
    );
  }

  const zoneNameOf = (id: string) =>
    id === "OUTSIDE" ? t("route.nearestExit") : (twin?.zones.find((z) => z.id === id)?.name ?? id);

  return (
    <Screen>
      {(fromCache || !online) && <Card style={styles.cachedCard}><Muted>{t("route.cached")}</Muted></Card>}

      {twin ? <RouteMap twin={twin} route={route} /> : null}

      <Card>
        <Heading>{t("route.nearestExit")}</Heading>
        <Text style={styles.summary}>
          {Math.round(route.safest.total_seconds / 60)} min · {Math.round(route.safest.total_length_m)} m
        </Text>
        <View style={styles.steps}>
          {route.safest.zones.map((id, index) => (
            <View key={`${id}-${index}`} style={styles.step}>
              <View style={[styles.stepDot, { backgroundColor: stepColour(route, index) }]} />
              <Text style={styles.stepText}>{zoneNameOf(id)}</Text>
            </View>
          ))}
        </View>
      </Card>

      {/* PRD §10.1's "with *why*". The reason comes from the routing engine,
          which knows which zone it declined and what it scored — the phone
          does not invent an explanation. */}
      <Card>
        <Heading>{t("route.why")}</Heading>
        <Body>{route.differs ? route.reason : t("route.same")}</Body>
      </Card>
    </Screen>
  );
}

/** Colour each step by the risk of the zone the leg leads into, so the line
 * on the map and the list underneath agree. */
function stepColour(route: SafeRoute, index: number): string {
  const leg = route.safest.legs[Math.min(index, route.safest.legs.length - 1)];
  if (!leg) return C.accent;
  const crs = leg.crs_downstream;
  const level: RiskLevel = crs >= 75 ? "red" : crs >= 50 ? "orange" : crs >= 25 ? "amber" : "green";
  return LEVEL_COLOR[level];
}

function RouteMap({ twin, route }: { twin: TwinVenue; route: SafeRoute }) {
  const centroids = zoneCentroids(twin);
  const line = route.safest.zones
    .map((id) => centroids.get(id))
    .filter((point) => point !== undefined);

  return (
    <View style={styles.mapWrap}>
      <VenueMap twin={twin} fillColor={() => "#ffffff10"} polyline={line} style={styles.map} />
    </View>
  );
}

const styles = StyleSheet.create({
  centre: { flex: 1, alignItems: "center", justifyContent: "center", gap: 14, padding: 24 },
  emptyText: { color: C.muted, fontSize: 14, lineHeight: 21, textAlign: "center" },
  host: { color: C.faint, fontSize: 11, fontFamily: "monospace" },
  cachedCard: { backgroundColor: "#2a2313" },
  mapWrap: { height: 240, borderRadius: 14, overflow: "hidden" },
  map: { flex: 1 },
  summary: { color: C.accent, fontSize: 18, fontWeight: "700", fontVariant: ["tabular-nums"] },
  steps: { gap: 10, marginTop: 4 },
  step: { flexDirection: "row", alignItems: "center", gap: 10 },
  stepDot: { width: 10, height: 10, borderRadius: 5 },
  stepText: { color: C.text, fontSize: 15 },
});
