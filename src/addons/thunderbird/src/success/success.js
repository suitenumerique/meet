const { applyAppName } = require("../common/helpers");
const { HttpError, exchangeSession } = require("../common/api");
const { consume } = require("../common/transitToken");
const { initI18n, translateUI } = require("../common/i18n");
const { reportFailure } = require("../common/signInFailure");

// Where the sign-in comes back to once the user is signed in to Meet: this
// page hands the session over to the add-on, through the backend, then closes
// the popup.

// Answers with which the backend says this sign-in can no longer complete:
// it does not know the transit token or its session any more.
const EXPIRED_STATUSES = new Set([400, 404]);

function show(selector) {
  document.querySelector(".spinner-container").hidden = true;
  document.querySelector(selector).hidden = false;
}

async function handSessionOver() {
  const transitToken = consume();
  if (!transitToken) {
    throw new Error("No transit token in sessionStorage");
  }
  await exchangeSession(transitToken);
}

async function main() {
  await initI18n();
  applyAppName();
  translateUI();

  try {
    await handSessionOver();
  } catch (err) {
    console.error("The sign-in could not be completed:", err);
    // Closing now would look like the user giving up. Say what happened, to
    // the add-on, which then closes the popup itself, and to the user.
    reportFailure(
      err instanceof HttpError && EXPIRED_STATUSES.has(err.status)
        ? "expired"
        : "failed",
    );
    show("#failure-msg");
    return;
  }

  show("#close-msg");
  window.close();
}

main().catch((err) => console.error(err));
