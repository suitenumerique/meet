const { HttpError, initSession, pollSession } = require("./api");
const { openTransitWindow } = require("./transitWindow");
const { defaultTiming, repeatUntil } = require("./timing");

const POLLING_INTERVAL_MS = 1000;
const POLLING_TIMEOUT_MS = 3 * 60 * 1000;
// The popup closes itself right after handing the session over, so a closed
// popup only means "cancelled" if the session is still pending a moment later.
const CLOSED_POPUP_GRACE_MS = 3000;
// Answers that asking again will not change: the session is unknown, expired
// or refused.
const FATAL_POLL_STATUSES = new Set([400, 401, 403, 404]);

/**
 * A sign-in that did not give a session. `reason` says why:
 *
 * - "cancelled": the user closed the popup;
 * - "timeout": nothing happened for as long as this add-on waits;
 * - "expired" and "failed": the sign-in page could not hand the session
 *   over, see signInFailure.js.
 */
class SignInError extends Error {
  constructor(reason) {
    super(`Sign-in ${reason}`);
    this.name = "SignInError";
    this.reason = reason;
  }
}

function isAuthenticated(sessionData) {
  return Boolean(
    sessionData?.state === "authenticated" && sessionData.access_token,
  );
}

// A sign-in can take minutes, with the user typing a password in the popup:
// one request lost to the network or to a restarting server must not end it.
async function pollOnce(csrfToken) {
  try {
    return await pollSession(csrfToken);
  } catch (err) {
    if (err instanceof HttpError && FATAL_POLL_STATUSES.has(err.status)) {
      throw err;
    }
    console.warn("Could not ask for the sign-in's progress, retrying:", err);
    return null;
  }
}

/**
 * Polls the backend until the user has signed in through the popup.
 *
 * Asking what became of the popup on every turn does three jobs. It notices
 * the user closing it. It notices the sign-in page saying that it failed,
 * which would otherwise look the same once the popup is closed. And, being an
 * extension API call, it keeps Thunderbird from suspending this event page in
 * the middle of a sign-in (an idle background script is stopped after 30
 * seconds, timers or not).
 */
async function waitForSession(csrfToken, popup, timing = defaultTiming) {
  let closedAt = null;

  const askOnce = async () => {
    const sessionData = await pollOnce(csrfToken);
    if (isAuthenticated(sessionData)) {
      return sessionData;
    }

    const { open, failure } = await popup.state();
    if (failure) {
      throw new SignInError(failure);
    }
    if (!open && closedAt === null) {
      closedAt = timing.now();
    }
    if (closedAt !== null && timing.now() - closedAt >= CLOSED_POPUP_GRACE_MS) {
      throw new SignInError("cancelled");
    }
    return undefined;
  };

  const sessionData = await repeatUntil(
    askOnce,
    { intervalMs: POLLING_INTERVAL_MS, timeoutMs: POLLING_TIMEOUT_MS },
    timing,
  );
  if (!sessionData) {
    throw new SignInError("timeout");
  }
  return sessionData;
}

/**
 * Signs the user in to Meet and resolves with the add-on session, a token
 * for the external API. Same transit-token flow as the Outlook add-in:
 * `init`, a popup where the user signs in and the page calls `exchange`,
 * then `poll` hands the token over, once.
 */
async function signIn(timing = defaultTiming) {
  const { transit_token: transitToken, csrf_token: csrfToken } =
    await initSession();
  const popup = await openTransitWindow(transitToken, timing);
  try {
    return await waitForSession(csrfToken, popup, timing);
  } finally {
    await popup.close();
  }
}

module.exports = {
  SignInError,
  signIn,
  waitForSession,
  POLLING_INTERVAL_MS,
  POLLING_TIMEOUT_MS,
  CLOSED_POPUP_GRACE_MS,
};
