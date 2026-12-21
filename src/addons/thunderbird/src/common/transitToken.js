// Where the transit token waits while the user signs in: the sessionStorage
// of the popup, which is kept per window and per origin, so the token is
// still there when the sign-in comes back to this origin, on success.html.
//
// Only the add-on puts it there, from src/common/transitWindow.js. No page
// ever takes a transit token from its URL or from another window: whoever
// could hand one over would get a token for the user signed in here.
const TRANSIT_TOKEN_KEY = "transitToken";

function consume() {
  try {
    const token = sessionStorage.getItem(TRANSIT_TOKEN_KEY);
    sessionStorage.removeItem(TRANSIT_TOKEN_KEY);
    return token;
  } catch (err) {
    console.error("Failed to read transit token:", err);
    return null;
  }
}

module.exports = { TRANSIT_TOKEN_KEY, consume };
