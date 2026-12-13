const { URLS } = require("./urls");

// A request that hangs is given up while the background script still runs
// (Thunderbird suspends it after 30 seconds without activity), so that the
// user gets an answer rather than a control stuck on "Adding…".
const REQUEST_TIMEOUT_MS = 20 * 1000;

class HttpError extends Error {
  constructor(status) {
    super(`HTTP ${status}`);
    this.name = "HttpError";
    this.status = status;
  }
}

function getCsrfToken() {
  return document.cookie
    .split(";")
    .filter((cookie) => cookie.trim().startsWith("csrftoken="))
    .map((cookie) => cookie.split("=")[1])
    .pop();
}

function authHeaders(session) {
  return {
    "Content-Type": "application/json",
    Authorization: `Bearer ${session.access_token}`,
  };
}

/**
 * Builds headers for CSRF-protected requests.
 *
 * Two CSRF flows coexist, as in the Outlook add-in:
 *
 * 1. Cookie-based (Django default): used by `exchange`, called from
 *    success.js, a page the Meet deployment serves itself. Django's CSRF
 *    middleware set the `csrftoken` cookie during the sign-in redirect, so
 *    `document.cookie` has it and no `csrfToken` argument is needed.
 * 2. Body-passed token: used by `poll`, called from the background script.
 *    It runs from a `moz-extension://` origin and cannot read the backend's
 *    cookies, so `init` returns the token in its JSON response and the
 *    caller passes it back explicitly.
 *
 * The `csrfToken` parameter takes precedence when provided.
 */
function csrfHeaders(csrfToken) {
  const token = csrfToken || getCsrfToken();
  return {
    "Content-Type": "application/json",
    ...(token && { "X-CSRFToken": token }),
  };
}

async function request(url, { session, csrf, csrfToken, ...opts } = {}) {
  const headers = {
    ...(session && authHeaders(session)),
    ...(csrf && csrfHeaders(csrfToken)),
    ...opts.headers,
  };
  const res = await fetch(url, {
    ...opts,
    headers,
    // The session endpoints rely on cookies: `addonsSid`, which `init` sets
    // and `poll` reads back from the background script (a cross-origin
    // request, hence SameSite=None on that cookie), and the Meet session for
    // `exchange`. Token-authenticated calls need none.
    credentials: session ? "omit" : "include",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!res.ok) throw new HttpError(res.status);
  return res.json();
}

module.exports = {
  HttpError,
  REQUEST_TIMEOUT_MS,
  initSession: () => request(URLS.init, { method: "POST" }),
  pollSession: (csrfToken) =>
    request(URLS.poll, {
      method: "POST",
      csrf: true,
      csrfToken,
    }),
  exchangeSession: (transitToken) =>
    request(URLS.exchange, {
      method: "POST",
      csrf: true,
      body: JSON.stringify({ transit_token: transitToken }),
    }),
  createRoom: (session) =>
    request(URLS.rooms, {
      method: "POST",
      session,
    }),
};
