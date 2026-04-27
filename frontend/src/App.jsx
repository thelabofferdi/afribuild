import { useMemo, useState } from "react";
import {
  computeRouting,
  createAlertSubscription,
  createContributionWithIdempotency,
  createModerationDecision,
  deactivateAlertSubscription,
  fetchAlertsPublicBBox,
  fetchFeedViewport,
  fetchHealth,
  fetchModerationQueue,
  fetchMyContributions,
  getMe,
  getPresignedMediaUrl,
  listAlertSubscriptions,
  listPrivateAlerts,
  loginUser,
  predictTraffic,
  refreshToken,
  registerUser,
  submitContribution,
  uploadFileToPresignedUrl,
} from "./api";

const DEFAULT_BOUNDS = {
  min_lat: 6.31,
  max_lat: 6.44,
  min_lng: 2.35,
  max_lng: 2.53,
};

function randomKey(prefix = "id") {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function asList(value) {
  return Array.isArray(value) ? value : [];
}

function parseCsv(input) {
  return String(input || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function formatDate(value) {
  if (!value) {
    return "-";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "-";
  }
  return date.toLocaleString();
}

export function App() {
  const [healthState, setHealthState] = useState("unknown");
  const [error, setError] = useState("");
  const [activity, setActivity] = useState("Ready");

  const [reporterEmail, setReporterEmail] = useState("reporter@example.com");
  const [reporterPassword, setReporterPassword] = useState("Password123");
  const [reporterAccessToken, setReporterAccessToken] = useState("");
  const [reporterRefreshToken, setReporterRefreshToken] = useState("");
  const [reporterProfile, setReporterProfile] = useState(null);

  const [moderatorEmail, setModeratorEmail] = useState("moderator@example.com");
  const [moderatorPassword, setModeratorPassword] = useState("Password123");
  const [moderatorToken, setModeratorToken] = useState("");
  const [moderatorProfile, setModeratorProfile] = useState(null);

  const [contribKind, setContribKind] = useState("text");
  const [contribCategory, setContribCategory] = useState("transport");
  const [contribTitle, setContribTitle] = useState("Embouteillage axe principal");
  const [contribBody, setContribBody] = useState("Traffic dense vers le centre-ville.");
  const [contribAudioUrl, setContribAudioUrl] = useState("s3://bucket/audio-demo.ogg");
  const [contribPhotoRef, setContribPhotoRef] = useState("s3://bucket/photo-demo.jpg");
  const [contribNote, setContribNote] = useState("Photo prise a 08h20.");
  const [contribLat, setContribLat] = useState("6.37");
  const [contribLng, setContribLng] = useState("2.43");
  const [contribFile, setContribFile] = useState(null);
  const [lastContributionId, setLastContributionId] = useState("");
  const [myContributions, setMyContributions] = useState([]);

  const [subscriptionCenterLat, setSubscriptionCenterLat] = useState("6.37");
  const [subscriptionCenterLng, setSubscriptionCenterLng] = useState("2.43");
  const [subscriptionRadius, setSubscriptionRadius] = useState("5000");
  const [subscriptionCategories, setSubscriptionCategories] = useState("transport,incident");
  const [subscriptions, setSubscriptions] = useState([]);
  const [privateAlerts, setPrivateAlerts] = useState([]);

  const [queueCategory, setQueueCategory] = useState("");
  const [moderationQueue, setModerationQueue] = useState([]);
  const [selectedContributionId, setSelectedContributionId] = useState("");
  const [decision, setDecision] = useState("approve");
  const [decisionReasonCode, setDecisionReasonCode] = useState("manual_review");
  const [decisionNotes, setDecisionNotes] = useState("");

  const [bounds, setBounds] = useState(DEFAULT_BOUNDS);
  const [publicCategory, setPublicCategory] = useState("");
  const [publicSeverity, setPublicSeverity] = useState("");
  const [feedItems, setFeedItems] = useState([]);
  const [publicAlerts, setPublicAlerts] = useState([]);

  const [routeOriginLat, setRouteOriginLat] = useState("6.37");
  const [routeOriginLng, setRouteOriginLng] = useState("2.43");
  const [routeDestLat, setRouteDestLat] = useState("6.45");
  const [routeDestLng, setRouteDestLng] = useState("2.50");
  const [routeMode, setRouteMode] = useState("voiture");
  const [routingData, setRoutingData] = useState(null);
  const [predictData, setPredictData] = useState(null);

  const canReporterAct = Boolean(reporterAccessToken);
  const canModeratorAct = Boolean(moderatorToken);

  const summary = useMemo(
    () => ({
      mine: myContributions.length,
      queue: moderationQueue.length,
      feed: feedItems.length,
      publicAlerts: publicAlerts.length,
      privateAlerts: privateAlerts.length,
      subscriptions: subscriptions.length,
    }),
    [myContributions.length, moderationQueue.length, feedItems.length, publicAlerts.length, privateAlerts.length, subscriptions.length],
  );

  function clearError() {
    setError("");
  }

  function fail(err, fallback) {
    setError(err?.message || fallback);
  }

  async function checkHealth() {
    clearError();
    try {
      const result = await fetchHealth();
      setHealthState(result?.status || "ok");
      setActivity("Health checked");
    } catch (err) {
      setHealthState("degraded");
      fail(err, "Health check failed");
    }
  }

  async function registerReporter() {
    clearError();
    try {
      await registerUser(reporterEmail.trim(), reporterPassword);
      setActivity("Reporter account created");
    } catch (err) {
      fail(err, "Reporter registration failed");
    }
  }

  async function loginReporter() {
    clearError();
    try {
      const tokens = await loginUser(reporterEmail.trim(), reporterPassword);
      const access = tokens?.access_token || "";
      const refresh = tokens?.refresh_token || "";
      setReporterAccessToken(access);
      setReporterRefreshToken(refresh);
      const me = await getMe(access);
      setReporterProfile(me || null);
      setActivity("Reporter logged in");
    } catch (err) {
      fail(err, "Reporter login failed");
    }
  }

  async function refreshReporterSession() {
    if (!reporterRefreshToken) {
      setError("No reporter refresh token");
      return;
    }
    clearError();
    try {
      const tokens = await refreshToken(reporterRefreshToken);
      const nextAccess = tokens?.access_token || "";
      const nextRefresh = tokens?.refresh_token || reporterRefreshToken;
      setReporterAccessToken(nextAccess);
      setReporterRefreshToken(nextRefresh);
      const me = await getMe(nextAccess);
      setReporterProfile(me || null);
      setActivity("Reporter session refreshed");
    } catch (err) {
      fail(err, "Reporter refresh failed");
    }
  }

  function logoutReporter() {
    setReporterAccessToken("");
    setReporterRefreshToken("");
    setReporterProfile(null);
    setSubscriptions([]);
    setPrivateAlerts([]);
    setMyContributions([]);
    setActivity("Reporter logged out");
  }

  async function loginModerator() {
    clearError();
    try {
      const tokens = await loginUser(moderatorEmail.trim(), moderatorPassword);
      const access = tokens?.access_token || "";
      setModeratorToken(access);
      const me = await getMe(access);
      setModeratorProfile(me || null);
      setActivity("Moderator logged in");
    } catch (err) {
      fail(err, "Moderator login failed");
    }
  }

  function logoutModerator() {
    setModeratorToken("");
    setModeratorProfile(null);
    setModerationQueue([]);
    setActivity("Moderator logged out");
  }

  async function loadMine() {
    if (!canReporterAct) {
      setError("Reporter authentication required");
      return;
    }
    clearError();
    try {
      const payload = await fetchMyContributions(reporterAccessToken, { limit: 40 });
      const items = asList(payload?.items);
      setMyContributions(items);
      if (items.length > 0 && !selectedContributionId) {
        setSelectedContributionId(items[0].id);
      }
      setActivity("Reporter contributions loaded");
    } catch (err) {
      fail(err, "Load my contributions failed");
    }
  }

  async function createUnifiedContribution() {
    if (!canReporterAct) {
      setError("Reporter authentication required");
      return;
    }

    clearError();
    try {
      let uploadedMediaRef = "";
      if (contribFile) {
        const signed = await getPresignedMediaUrl(
          reporterAccessToken,
          contribFile.name,
          contribFile.type || "image/jpeg",
        );
        await uploadFileToPresignedUrl(signed.upload_url, contribFile);
        uploadedMediaRef = signed.media_ref;
      }

      const lat = Number(contribLat);
      const lng = Number(contribLng);

      let payload = null;
      if (contribKind === "text") {
        payload = {
          kind: "text",
          title: contribTitle,
          body: contribBody,
          category: contribCategory,
          lat,
          lng,
          media_refs: uploadedMediaRef ? [uploadedMediaRef] : [],
        };
      } else if (contribKind === "voice") {
        payload = {
          kind: "voice",
          audio_url: uploadedMediaRef || contribAudioUrl,
          lang: "fon",
          category_hint: contribCategory,
          lat,
          lng,
        };
      } else {
        payload = {
          kind: "photo",
          media_ref: uploadedMediaRef || contribPhotoRef,
          note: contribNote,
          category_hint: contribCategory,
          lat,
          lng,
        };
      }

      const result = await createContributionWithIdempotency(
        reporterAccessToken,
        payload,
        randomKey("contrib"),
      );
      const id = result?.contribution?.id || "";
      setLastContributionId(id);
      if (id) {
        setSelectedContributionId(id);
      }
      await loadMine();
      setActivity(`Contribution created (${id || "unknown"})`);
    } catch (err) {
      fail(err, "Create contribution failed");
    }
  }

  async function submitSelectedContribution() {
    if (!canReporterAct) {
      setError("Reporter authentication required");
      return;
    }
    if (!selectedContributionId) {
      setError("No contribution selected");
      return;
    }
    clearError();
    try {
      await submitContribution(reporterAccessToken, selectedContributionId);
      await loadMine();
      setActivity(`Contribution submitted (${selectedContributionId})`);
    } catch (err) {
      fail(err, "Submit contribution failed");
    }
  }

  async function createViewportSubscription() {
    if (!canReporterAct) {
      setError("Reporter authentication required");
      return;
    }
    clearError();
    try {
      await createAlertSubscription(reporterAccessToken, {
        center_lat: Number(subscriptionCenterLat),
        center_lng: Number(subscriptionCenterLng),
        radius_m: Number(subscriptionRadius),
        categories: parseCsv(subscriptionCategories),
        transport_mode: routeMode,
      });
      await loadSubscriptions();
      setActivity("Alert subscription created");
    } catch (err) {
      fail(err, "Create subscription failed");
    }
  }

  async function loadSubscriptions() {
    if (!canReporterAct) {
      setError("Reporter authentication required");
      return;
    }
    clearError();
    try {
      const [subsPayload, alertsPayload] = await Promise.all([
        listAlertSubscriptions(reporterAccessToken, true),
        listPrivateAlerts(reporterAccessToken, 40),
      ]);
      setSubscriptions(asList(subsPayload?.items));
      setPrivateAlerts(asList(alertsPayload?.items));
      setActivity("Private alerts and subscriptions loaded");
    } catch (err) {
      fail(err, "Load subscriptions failed");
    }
  }

  async function disableSubscription(subscriptionId) {
    if (!canReporterAct) {
      return;
    }
    clearError();
    try {
      await deactivateAlertSubscription(reporterAccessToken, subscriptionId);
      await loadSubscriptions();
      setActivity(`Subscription disabled (${subscriptionId.slice(0, 8)})`);
    } catch (err) {
      fail(err, "Disable subscription failed");
    }
  }

  async function loadModerationQueue() {
    if (!canModeratorAct) {
      setError("Moderator authentication required");
      return;
    }
    clearError();
    try {
      const payload = await fetchModerationQueue(moderatorToken, {
        category: queueCategory || undefined,
        limit: 80,
      });
      const items = asList(payload?.items);
      setModerationQueue(items);
      if (!selectedContributionId && items.length > 0) {
        setSelectedContributionId(items[0].contribution_id);
      }
      setActivity(`Moderation queue loaded (${items.length})`);
    } catch (err) {
      fail(err, "Load moderation queue failed");
    }
  }

  async function applyDecision() {
    if (!canModeratorAct) {
      setError("Moderator authentication required");
      return;
    }
    if (!selectedContributionId) {
      setError("No contribution selected for moderation");
      return;
    }
    clearError();
    try {
      await createModerationDecision(
        moderatorToken,
        {
          contribution_id: selectedContributionId,
          decision,
          reason_code: decisionReasonCode,
          notes: decisionNotes || undefined,
        },
        randomKey("mod"),
      );
      await loadModerationQueue();
      setActivity(`Moderation decision applied (${decision})`);
    } catch (err) {
      fail(err, "Apply moderation decision failed");
    }
  }

  async function loadPublicData() {
    clearError();
    try {
      const [feedPayload, alertsPayload] = await Promise.all([
        fetchFeedViewport(bounds, publicCategory || undefined, 100),
        fetchAlertsPublicBBox(bounds, publicCategory || undefined, publicSeverity || undefined, 300),
      ]);
      setFeedItems(asList(feedPayload?.items));
      setPublicAlerts(asList(alertsPayload?.items));
      setActivity("Public feed and alerts loaded");
    } catch (err) {
      fail(err, "Load public data failed");
    }
  }

  async function runRoutingProbe() {
    clearError();
    try {
      const origin = { lat: Number(routeOriginLat), lng: Number(routeOriginLng) };
      const destination = { lat: Number(routeDestLat), lng: Number(routeDestLng) };
      const [routing, prediction] = await Promise.all([
        computeRouting({
          origin,
          destination,
          mode: routeMode,
          options: {
            alternatives: 3,
            avoid_categories: [],
            prefer_fastest: true,
          },
        }),
        predictTraffic({
          origin,
          destination,
          mode: routeMode,
          departure_time: new Date().toISOString(),
          include_alternatives: true,
        }),
      ]);
      setRoutingData(routing || null);
      setPredictData(prediction || null);
      setActivity("Routing and traffic prediction completed");
    } catch (err) {
      fail(err, "Routing probe failed");
    }
  }

  return (
    <div className="page">
      <header className="header">
        <div>
          <h1>AfiBuild Concrete Ops Console</h1>
          <p>End-to-end workflow: reporter to submit to moderation to public visibility</p>
        </div>
        <div className={`badge badge-${healthState}`}>health: {healthState}</div>
      </header>

      <section className="summary">
        <article><strong>{summary.mine}</strong><span>my contributions</span></article>
        <article><strong>{summary.queue}</strong><span>moderation queue</span></article>
        <article><strong>{summary.feed}</strong><span>public feed</span></article>
        <article><strong>{summary.publicAlerts}</strong><span>public alerts</span></article>
        <article><strong>{summary.privateAlerts}</strong><span>private alerts</span></article>
        <article><strong>{summary.subscriptions}</strong><span>subscriptions</span></article>
      </section>

      <main className="grid">
        <section className="card">
          <h2>0. Platform Health</h2>
          <div className="actions">
            <button type="button" onClick={() => void checkHealth()}>Check health</button>
            <button type="button" className="ghost" onClick={() => setError("")}>Clear error</button>
          </div>
          <p className="status">{activity}</p>
          {error ? <p className="error">{error}</p> : null}
        </section>

        <section className="card">
          <h2>1. Reporter Auth</h2>
          <div className="fields two">
            <label>Email<input type="email" value={reporterEmail} onChange={(e) => setReporterEmail(e.target.value)} /></label>
            <label>Password<input type="password" value={reporterPassword} onChange={(e) => setReporterPassword(e.target.value)} /></label>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void registerReporter()}>Register reporter</button>
            <button type="button" onClick={() => void loginReporter()}>Login reporter</button>
            <button type="button" className="ghost" onClick={() => void refreshReporterSession()}>Refresh token</button>
            <button type="button" className="ghost" onClick={logoutReporter}>Logout</button>
          </div>
          <p className="mono">reporter token: {reporterAccessToken ? `${reporterAccessToken.slice(0, 22)}...` : "none"}</p>
          <p className="mono">reporter user: {reporterProfile?.email || "guest"}</p>
        </section>

        <section className="card">
          <h2>2. Reporter Contribution</h2>
          <div className="fields three">
            <label>
              Kind
              <select value={contribKind} onChange={(e) => setContribKind(e.target.value)}>
                <option value="text">text</option>
                <option value="voice">voice</option>
                <option value="photo">photo</option>
              </select>
            </label>
            <label>Category<input value={contribCategory} onChange={(e) => setContribCategory(e.target.value)} /></label>
            <label>Title<input value={contribTitle} onChange={(e) => setContribTitle(e.target.value)} /></label>
            <label>Lat<input value={contribLat} onChange={(e) => setContribLat(e.target.value)} /></label>
            <label>Lng<input value={contribLng} onChange={(e) => setContribLng(e.target.value)} /></label>
            <label>File (optional)<input type="file" onChange={(e) => setContribFile(e.target.files?.[0] || null)} /></label>
          </div>

          {contribKind === "text" ? (
            <label>Body<textarea rows={3} value={contribBody} onChange={(e) => setContribBody(e.target.value)} /></label>
          ) : null}
          {contribKind === "voice" ? (
            <label>Audio URL<textarea rows={2} value={contribAudioUrl} onChange={(e) => setContribAudioUrl(e.target.value)} /></label>
          ) : null}
          {contribKind === "photo" ? (
            <>
              <label>Photo ref<textarea rows={2} value={contribPhotoRef} onChange={(e) => setContribPhotoRef(e.target.value)} /></label>
              <label>Photo note<textarea rows={2} value={contribNote} onChange={(e) => setContribNote(e.target.value)} /></label>
            </>
          ) : null}

          <div className="actions">
            <button type="button" onClick={() => void createUnifiedContribution()}>Create contribution draft</button>
            <button type="button" onClick={() => void loadMine()}>Load my contributions</button>
            <button type="button" className="alt" onClick={() => void submitSelectedContribution()}>Submit selected draft</button>
          </div>

          <label>
            Selected contribution id
            <input value={selectedContributionId} onChange={(e) => setSelectedContributionId(e.target.value)} />
          </label>
          <p className="mono">last created: {lastContributionId || "none"}</p>

          <ul className="list">
            {myContributions.slice(0, 10).map((item) => (
              <li key={item.id}>
                <button type="button" className="mini" onClick={() => setSelectedContributionId(item.id)}>pick</button>
                <span>{item.id.slice(0, 8)} - {item.category} - {item.status} - {formatDate(item.created_at)}</span>
              </li>
            ))}
            {myContributions.length === 0 ? <li className="muted">no contribution loaded</li> : null}
          </ul>
        </section>

        <section className="card">
          <h2>3. Reporter Alerts</h2>
          <div className="fields three">
            <label>Center lat<input value={subscriptionCenterLat} onChange={(e) => setSubscriptionCenterLat(e.target.value)} /></label>
            <label>Center lng<input value={subscriptionCenterLng} onChange={(e) => setSubscriptionCenterLng(e.target.value)} /></label>
            <label>Radius m<input value={subscriptionRadius} onChange={(e) => setSubscriptionRadius(e.target.value)} /></label>
            <label className="span-3">Categories CSV<input value={subscriptionCategories} onChange={(e) => setSubscriptionCategories(e.target.value)} /></label>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void createViewportSubscription()}>Create subscription</button>
            <button type="button" onClick={() => void loadSubscriptions()}>Load subscriptions + private alerts</button>
          </div>

          <ul className="list">
            {subscriptions.slice(0, 8).map((sub) => (
              <li key={sub.id}>
                <button type="button" className="mini" onClick={() => void disableSubscription(sub.id)}>disable</button>
                <span>{sub.id.slice(0, 8)} - {sub.is_active ? "active" : "inactive"} - r={Math.round(sub.radius_m)}</span>
              </li>
            ))}
            {subscriptions.length === 0 ? <li className="muted">no subscription loaded</li> : null}
          </ul>

          <ul className="list">
            {privateAlerts.slice(0, 8).map((item) => (
              <li key={item.id}><span>{item.id.slice(0, 8)} - {item.category || "n/a"} - {item.severity || "n/a"}</span></li>
            ))}
            {privateAlerts.length === 0 ? <li className="muted">no private alerts loaded</li> : null}
          </ul>
        </section>

        <section className="card">
          <h2>4. Moderator Auth</h2>
          <div className="fields two">
            <label>Email<input type="email" value={moderatorEmail} onChange={(e) => setModeratorEmail(e.target.value)} /></label>
            <label>Password<input type="password" value={moderatorPassword} onChange={(e) => setModeratorPassword(e.target.value)} /></label>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void loginModerator()}>Login moderator</button>
            <button type="button" className="ghost" onClick={logoutModerator}>Logout moderator</button>
          </div>
          <p className="mono">moderator token: {moderatorToken ? `${moderatorToken.slice(0, 22)}...` : "none"}</p>
          <p className="mono">moderator user: {moderatorProfile?.email || "none"}</p>
        </section>

        <section className="card">
          <h2>5. Moderation Queue</h2>
          <div className="fields two">
            <label>Queue category<input value={queueCategory} onChange={(e) => setQueueCategory(e.target.value)} /></label>
            <label>Decision reason code<input value={decisionReasonCode} onChange={(e) => setDecisionReasonCode(e.target.value)} /></label>
            <label>
              Decision
              <select value={decision} onChange={(e) => setDecision(e.target.value)}>
                <option value="approve">approve</option>
                <option value="reject">reject</option>
                <option value="escalate">escalate</option>
              </select>
            </label>
            <label>Selected contribution<input value={selectedContributionId} onChange={(e) => setSelectedContributionId(e.target.value)} /></label>
          </div>
          <label>Decision notes<textarea rows={2} value={decisionNotes} onChange={(e) => setDecisionNotes(e.target.value)} /></label>
          <div className="actions">
            <button type="button" onClick={() => void loadModerationQueue()}>Load moderation queue</button>
            <button type="button" className="alt" onClick={() => void applyDecision()}>Apply decision</button>
          </div>

          <ul className="list">
            {moderationQueue.slice(0, 10).map((item) => (
              <li key={item.contribution_id}>
                <button type="button" className="mini" onClick={() => setSelectedContributionId(item.contribution_id)}>pick</button>
                <span>{item.contribution_id.slice(0, 8)} - {item.category} - {item.status}</span>
              </li>
            ))}
            {moderationQueue.length === 0 ? <li className="muted">queue not loaded</li> : null}
          </ul>
        </section>

        <section className="card">
          <h2>6. Public Verification</h2>
          <div className="fields four">
            <label>min_lat<input value={bounds.min_lat} onChange={(e) => setBounds((v) => ({ ...v, min_lat: Number(e.target.value) }))} /></label>
            <label>max_lat<input value={bounds.max_lat} onChange={(e) => setBounds((v) => ({ ...v, max_lat: Number(e.target.value) }))} /></label>
            <label>min_lng<input value={bounds.min_lng} onChange={(e) => setBounds((v) => ({ ...v, min_lng: Number(e.target.value) }))} /></label>
            <label>max_lng<input value={bounds.max_lng} onChange={(e) => setBounds((v) => ({ ...v, max_lng: Number(e.target.value) }))} /></label>
            <label>category<input value={publicCategory} onChange={(e) => setPublicCategory(e.target.value)} /></label>
            <label>severity<input value={publicSeverity} onChange={(e) => setPublicSeverity(e.target.value)} /></label>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void loadPublicData()}>Load public feed + alerts</button>
          </div>

          <ul className="list">
            {feedItems.slice(0, 8).map((item) => (
              <li key={item.id}><span>feed {item.id.slice(0, 8)} - {item.category} - {formatDate(item.published_at)}</span></li>
            ))}
            {feedItems.length === 0 ? <li className="muted">no feed loaded</li> : null}
          </ul>

          <ul className="list">
            {publicAlerts.slice(0, 8).map((item) => (
              <li key={item.id}><span>alert {item.id.slice(0, 8)} - {item.category || "n/a"} - {item.severity || "n/a"}</span></li>
            ))}
            {publicAlerts.length === 0 ? <li className="muted">no public alerts loaded</li> : null}
          </ul>
        </section>

        <section className="card">
          <h2>7. Routing + Traffic Probe</h2>
          <div className="fields four">
            <label>origin lat<input value={routeOriginLat} onChange={(e) => setRouteOriginLat(e.target.value)} /></label>
            <label>origin lng<input value={routeOriginLng} onChange={(e) => setRouteOriginLng(e.target.value)} /></label>
            <label>dest lat<input value={routeDestLat} onChange={(e) => setRouteDestLat(e.target.value)} /></label>
            <label>dest lng<input value={routeDestLng} onChange={(e) => setRouteDestLng(e.target.value)} /></label>
            <label>
              mode
              <select value={routeMode} onChange={(e) => setRouteMode(e.target.value)}>
                <option value="voiture">voiture</option>
                <option value="moto">moto</option>
                <option value="pieton">pieton</option>
              </select>
            </label>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void runRoutingProbe()}>Run routing + prediction</button>
          </div>

          <pre className="output">{JSON.stringify({ routingData, predictData }, null, 2)}</pre>
        </section>
      </main>
    </div>
  );
}
