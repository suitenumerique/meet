const { URLS } = require("./urls");

// How success.html tells the add-on that the sign-in could not be completed
// there, and why: in the fragment of its own address, which the add-on, and
// nothing else, reads from the popup it opened.
//
// - "expired": the backend no longer knows the transit token or its session.
//   A transit token is good for two minutes, a sign-in can take longer.
// - "failed": anything else, a server error for instance.
//
// Without it the page could only close, which is also what a user giving up
// does. A page saying this without cause ends a sign-in, nothing more.
const SIGN_IN_FAILURES = new Set(["expired", "failed"]);

// For success.html: say it in the page's address, without loading anything.
function reportFailure(reason) {
  window.history.replaceState(null, "", `#${reason}`);
}

// For the add-on: what the address of the popup says, null when all is well.
function failureReason(url) {
  if (typeof url !== "string") {
    return null;
  }
  const fragmentAt = url.indexOf("#");
  if (fragmentAt === -1 || url.slice(0, fragmentAt) !== URLS.successPage) {
    return null;
  }
  const reason = url.slice(fragmentAt + 1);
  return SIGN_IN_FAILURES.has(reason) ? reason : null;
}

module.exports = { failureReason, reportFailure };
