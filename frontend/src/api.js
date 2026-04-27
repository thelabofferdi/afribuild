const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";
const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL || "";

function buildUrl(path, params) {
  const url = new URL(`${API_BASE_URL}${path}`, window.location.origin);
  if (params) {
    Object.entries(params).forEach(([key, value]) => {
      if (value === undefined || value === null || value === "") {
        return;
      }
      url.searchParams.set(key, String(value));
    });
  }
  return url.toString();
}

async function request(path, { method = "GET", params, body, token, headers } = {}) {
  const response = await fetch(buildUrl(path, params), {
    method,
    headers: {
      Accept: "application/json",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(headers || {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const message = payload?.error?.message || payload?.detail || `HTTP ${response.status}`;
    const code = payload?.error?.code || "HTTP_ERROR";
    throw new Error(`${code}: ${message}`);
  }

  if (payload && typeof payload === "object" && "data" in payload) {
    return payload.data;
  }
  return payload;
}

function toWebSocketBaseUrl() {
  if (WS_BASE_URL) {
    return WS_BASE_URL.replace(/\/$/, "");
  }
  if (API_BASE_URL) {
    if (API_BASE_URL.startsWith("https://")) {
      return API_BASE_URL.replace("https://", "wss://").replace(/\/$/, "");
    }
    if (API_BASE_URL.startsWith("http://")) {
      return API_BASE_URL.replace("http://", "ws://").replace(/\/$/, "");
    }
  }
  if (window.location.port === "5173") {
    return "ws://localhost:8000";
  }
  return window.location.origin.replace(/^http/, "ws");
}

export function fetchHealth() {
  return request("/health");
}

export function fetchFeedViewport(bounds, category, limit = 100) {
  return request("/v1/feed/viewport", {
    params: {
      min_lat: bounds.min_lat,
      max_lat: bounds.max_lat,
      min_lng: bounds.min_lng,
      max_lng: bounds.max_lng,
      category,
      limit,
    },
  });
}

export function fetchFeaturesBBox(bounds, category, limit = 300) {
  return request("/v1/features", {
    params: {
      bbox: `${bounds.min_lng},${bounds.min_lat},${bounds.max_lng},${bounds.max_lat}`,
      category,
      limit,
    },
  });
}

export function fetchAlertsPublicBBox(bounds, category, severity, limit = 300) {
  return request("/v1/alerts/public/bbox", {
    params: {
      min_lat: bounds.min_lat,
      max_lat: bounds.max_lat,
      min_lng: bounds.min_lng,
      max_lng: bounds.max_lng,
      category,
      severity,
      limit,
    },
  });
}

export function fetchMapLayers({ lat, lng, radius_m = 2000, layer, limit = 150 }) {
  return request("/v1/map/layers", {
    params: {
      lat,
      lng,
      radius_m,
      layer,
      limit,
    },
  });
}

export function computeRouting(payload) {
  return request("/v1/routing/compute", {
    method: "POST",
    body: payload,
  });
}

export function predictTraffic(payload) {
  return request("/v1/predict/traffic", {
    method: "POST",
    body: payload,
  });
}

export function registerUser(email, password) {
  return request("/v1/auth/register", {
    method: "POST",
    body: { email, password, consent: true },
  });
}

export function loginUser(email, password) {
  return request("/v1/auth/login", {
    method: "POST",
    body: { email, password },
  });
}

export function refreshToken(refresh_token) {
  return request("/v1/auth/refresh", {
    method: "POST",
    body: { refresh_token },
  });
}

export function devPromoteSelf(token, role = "moderator") {
  return request("/v1/auth/dev/promote-self", {
    method: "POST",
    token,
    body: { role },
  });
}

export function getMe(token) {
  return request("/v1/auth/me", { token });
}

export function createAlertSubscription(token, payload) {
  return request("/v1/alerts/subscriptions", {
    method: "POST",
    token,
    body: payload,
  });
}

export function listAlertSubscriptions(token, includeInactive = false) {
  return request("/v1/alerts/subscriptions", {
    token,
    params: { include_inactive: includeInactive ? "true" : "false" },
  });
}

export function deactivateAlertSubscription(token, subscriptionId) {
  return request(`/v1/alerts/subscriptions/${subscriptionId}`, {
    method: "DELETE",
    token,
  });
}

export function listPrivateAlerts(token, limit = 20) {
  return request("/v1/alerts", {
    token,
    params: { limit },
  });
}

export function fetchMyContributions(token, { limit = 20, cursor, status } = {}) {
  return request("/v1/contributions/mine", {
    token,
    params: { limit, cursor, status },
  });
}

export function fetchPublicContribution(contributionId) {
  return request(`/v1/contributions/public/${contributionId}`);
}

export function submitContribution(token, contributionId) {
  return request(`/v1/contributions/${contributionId}/submit`, {
    method: "POST",
    token,
  });
}

export function fetchModerationQueue(token, { category, limit = 50, cursor } = {}) {
  return request("/v1/moderation/queue", {
    token,
    params: {
      category,
      limit,
      cursor,
    },
  });
}

export function createModerationDecision(token, payload, idempotencyKey) {
  return request("/v1/moderation/decisions", {
    method: "POST",
    token,
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    body: payload,
  });
}

export function sendContributionFeedback(token, contributionId, { vote, reason, correction, idempotencyKey }) {
  return request(`/v1/contributions/${contributionId}/feedback`, {
    method: "POST",
    token,
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    body: {
      vote,
      reason,
      correction,
    },
  });
}

export function getPresignedMediaUrl(token, filename, contentType) {
  return request("/v1/media/presigned-url", {
    method: "POST",
    token,
    body: { filename, content_type: contentType },
  });
}

export async function uploadFileToPresignedUrl(uploadUrl, file) {
  const response = await fetch(uploadUrl, {
    method: "PUT",
    headers: {
      "Content-Type": file.type || "application/octet-stream",
    },
    body: file,
  });
  if (!response.ok) {
    throw new Error(`UPLOAD_ERROR: HTTP ${response.status}`);
  }
}

export function createContributionWithIdempotency(token, payload, idempotencyKey) {
  return request("/v1/contribute", {
    method: "POST",
    token,
    headers: { "Idempotency-Key": idempotencyKey },
    body: payload,
  });
}

export function buildPublicAlertsWsUrl({ category, severity, lat, lng, radius_m } = {}) {
  const url = new URL(`${toWebSocketBaseUrl()}/v1/alerts/public/ws`);
  if (category) {
    url.searchParams.set("category", category);
  }
  if (severity) {
    url.searchParams.set("severity", severity);
  }
  if (lat !== undefined && lat !== null) {
    url.searchParams.set("lat", String(lat));
  }
  if (lng !== undefined && lng !== null) {
    url.searchParams.set("lng", String(lng));
  }
  if (radius_m !== undefined && radius_m !== null) {
    url.searchParams.set("radius_m", String(radius_m));
  }
  return url.toString();
}

export function buildPrivateAlertsWsUrl(token) {
  const url = new URL(`${toWebSocketBaseUrl()}/v1/alerts/ws`);
  url.searchParams.set("token", token);
  return url.toString();
}

export function buildFeedViewportWsUrl(bounds, category) {
  const url = new URL(`${toWebSocketBaseUrl()}/v1/feed/viewport/ws`);
  url.searchParams.set("min_lat", String(bounds.min_lat));
  url.searchParams.set("max_lat", String(bounds.max_lat));
  url.searchParams.set("min_lng", String(bounds.min_lng));
  url.searchParams.set("max_lng", String(bounds.max_lng));
  if (category) {
    url.searchParams.set("category", category);
  }
  return url.toString();
}
