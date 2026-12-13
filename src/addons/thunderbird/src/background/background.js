const { BASE_URL } = require("../common");
const { HttpError, createRoom } = require("../common/api");
const { SignInError, signIn } = require("../common/signIn");
const { saveSession, loadSession, clearSession } = require("../common/session");
const { buildLocationValue, roomUrl } = require("../common/meetingLink");
const { buildMeetingDetails } = require("../common/meetingDetails");
const { initI18n, t } = require("../common/i18n");

// This is a Manifest V3 event page: Thunderbird stops it when it has been
// idle for 30 seconds and starts it again for the next event. What must
// outlive that is kept in storage, not in module state, and the listeners at
// the bottom of this file are registered synchronously, each time it runs.

const i18nReady = initI18n(browser.i18n.getUILanguage());

// Several event dialogs may ask for a link while nobody is signed in yet:
// they share one popup.
let pendingSignIn = null;

function signInOnce() {
  if (!pendingSignIn) {
    pendingSignIn = signIn()
      .then(async (session) => {
        await saveSession(session);
        return session;
      })
      .finally(() => {
        pendingSignIn = null;
      });
  }
  return pendingSignIn;
}

async function createMeetingRoom() {
  const session = await loadSession();
  if (session) {
    try {
      return await createRoom(session);
    } catch (err) {
      // The backend no longer accepts the stored token (revoked, or its
      // signing key changed): forget it and sign in again.
      const rejected =
        err instanceof HttpError && [401, 403].includes(err.status);
      if (!rejected) throw err;
      await clearSession();
    }
  }
  return createRoom(await signInOnce());
}

// What to tell the user for each way a sign-in ends without a session. Only
// closing the popup is theirs to undo: the rest is worth reporting as it is.
const SIGN_IN_MESSAGES = new Map([
  ["cancelled", "meeting.error.cancelled"],
  ["timeout", "meeting.error.expired"],
  ["expired", "meeting.error.expired"],
  ["failed", "meeting.error.failed"],
]);

function errorMessage(err) {
  if (err instanceof SignInError) {
    return t(SIGN_IN_MESSAGES.get(err.reason) ?? "meeting.error.failed");
  }
  return t("meeting.error.retry");
}

async function handleAddRequested(requestId) {
  await i18nReady;
  try {
    const room = await createMeetingRoom();
    // The link goes to the Location field, the details to the description.
    const url = buildLocationValue(room);
    await browser.meetingLink.applyResult(requestId, {
      ok: true,
      url,
      details: buildMeetingDetails(room, url),
    });
  } catch (err) {
    console.error("Failed to add a meeting link:", err);
    await browser.meetingLink.applyResult(requestId, {
      ok: false,
      error: errorMessage(err),
    });
  }
}

function handleJoinRequested(url) {
  // What is opened is the address as this script reads it, not the text the
  // event held: nothing else of the deployment, and nothing a browser could
  // read differently.
  const room = roomUrl(url);
  if (!room) {
    console.error("Refusing to open what is not a room of", BASE_URL);
    return;
  }
  // A meeting needs the camera and the microphone: hand it to the user's
  // browser rather than a Thunderbird tab.
  browser.windows.openDefaultBrowser(room);
}

// Tells the privileged script which links are ours and how to label its
// control, in the language of Thunderbird's interface.
async function configure() {
  await i18nReady;
  await browser.meetingLink.configure({
    baseUrl: BASE_URL,
    labels: {
      add: t("meeting.add_link"),
      adding: t("meeting.generating"),
      added: t("meeting.link_inserted"),
      join: t("meeting.join"),
      error: t("meeting.error.retry"),
    },
  });
}

browser.meetingLink.onAddRequested.addListener(handleAddRequested);
browser.meetingLink.onJoinRequested.addListener(handleJoinRequested);
// With this listener Thunderbird runs the script once at every start, which
// is what gets configure() called before the first event dialog opens.
browser.runtime.onStartup.addListener(() => {});

configure().catch((err) => console.error("Failed to configure:", err));
