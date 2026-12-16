const { HttpError, initSession, pollSession } = require("./api");
const { openTransitWindow } = require("./transitWindow");
const { defaultTiming } = require("./timing");

const POLLING_INTERVAL_MS = 1000;
const POLLING_TIMEOUT_MS = 3 * 60 * 1000;
// The popup closes itself right after handing the session over, so a closed
// popup only means "cancelled" if the session is still pending a moment later.
const CLOSED_POPUP_GRACE_MS = 3000;
// Answers that asking again will not change: the session is unknown, expired
// or refused.
const FATAL_POLL_STATUSES = [400, 401, 403, 404];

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
    if (err instanceof HttpError && FATAL_POLL_STATUSES.includes(err.status)) {
      throw err;
    }
    console.warn("Could not ask for the sign-in's progress, retrying:", err);
    return null;
  }
}

/**
 * Polls the backend until the user has signed in through the popup.
 *
 * Asking whether the popup is still open on every turn does two jobs: it
 * notices the user closing it, and, being an extension API call, it keeps
 * Thunderbird from suspending this event page in the middle of a sign-in
 * (an idle background script is stopped after 30 seconds, timers or not).
 */
async function waitForSession(csrfToken, popup, timing = defaultTiming) {
  const deadline = timing.now() + POLLING_TIMEOUT_MS;
  let closedAt = null;

  while (timing.now() < deadline) {
    const sessionData = await pollOnce(csrfToken);
    if (isAuthenticated(sessionData)) {
      return sessionData;
    }

    if (closedAt === null && !(await popup.isOpen())) {
      closedAt = timing.now();
    }
    if (closedAt !== null && timing.now() - closedAt >= CLOSED_POPUP_GRACE_MS) {
      throw new SignInError("cancelled");
    }

    await timing.sleep(POLLING_INTERVAL_MS);
  }

  throw new SignInError("timeout");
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
