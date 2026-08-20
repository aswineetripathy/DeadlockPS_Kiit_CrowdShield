import { Redirect } from "expo-router";

import { useApp } from "../lib/app-state";
import { Loading, Screen } from "../lib/ui";

/** The gate. Three questions, in the order PRD §10 asks them: has this person
 * consented, which role are they in, and therefore which app do they get.
 *
 * It renders a spinner rather than a default while settings load. Flashing the
 * consent screen at someone who answered it last week — and making them
 * wonder whether their answer stuck — is exactly the kind of thing §10.4's
 * "non-dark-pattern" requirement is about.
 */
export default function Index() {
  const { ready, consent, role } = useApp();

  if (!ready) {
    return (
      <Screen scroll={false}>
        <Loading />
      </Screen>
    );
  }
  if (consent === null) return <Redirect href="/consent" />;
  return <Redirect href={role === "marshal" ? "/tasks" : "/home"} />;
}
