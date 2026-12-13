// The token is kept in browser.storage.session: in Thunderbird's memory, for
// this add-on alone. It outlives the suspension of the background script, is
// never written to disk and is gone when Thunderbird quits. The popup then
// opens again, and closes by itself while the identity provider still has the
// user's session.
const SESSION_KEY = "meetSession";

// Do not hand out a token about to expire while the request is on its way.
const EXPIRY_MARGIN_MS = 30 * 1000;

function saveSession(data) {
  if (!data?.access_token) {
    return Promise.reject(new Error("Missing access_token"));
  }

  const expiresInSeconds = Number(data.expires_in);
  const expiresAt =
    Number.isFinite(expiresInSeconds) && expiresInSeconds > 0
      ? new Date(Date.now() + expiresInSeconds * 1000).toISOString()
      : null;

  return browser.storage.session.set({
    [SESSION_KEY]: {
      ...data,
      expiresAt,
      savedAt: new Date().toISOString(),
    },
  });
}

async function loadSession() {
  const stored = await browser.storage.session.get(SESSION_KEY);
  const session = stored[SESSION_KEY];

  if (!session?.access_token) return null;

  // Fail closed if expiry is missing: the backend is expected to send
  // expires_in.
  const expiresTs = Date.parse(session.expiresAt);
  if (
    !Number.isFinite(expiresTs) ||
    Date.now() >= expiresTs - EXPIRY_MARGIN_MS
  ) {
    await clearSession();
    return null;
  }

  return session;
}

function clearSession() {
  return browser.storage.session.remove(SESSION_KEY);
}

module.exports = {
  saveSession,
  loadSession,
  clearSession,
};
