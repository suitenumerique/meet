const { BASE_URL } = require("./index");

const ADDONS_BASE_URL = `${BASE_URL}/api/v1.0/addons/sessions`;
const PAGES_BASE_URL = `${BASE_URL}/addons/thunderbird`;

const URLS = {
  authenticate: `${BASE_URL}/api/v1.0/authenticate/`,
  successPage: `${PAGES_BASE_URL}/success.html`,
  transitPage: `${PAGES_BASE_URL}/transit.html`,
  init: `${ADDONS_BASE_URL}/init/`,
  poll: `${ADDONS_BASE_URL}/poll/`,
  exchange: `${ADDONS_BASE_URL}/exchange/`,
  rooms: `${BASE_URL}/external-api/v1.0/rooms/`,
};

// Where the popup goes to sign the user in: Meet's own sign-in, which comes
// back to the success page once done.
function signInUrl() {
  const url = new URL(URLS.authenticate);
  url.searchParams.set("returnTo", URLS.successPage);
  return url.toString();
}

module.exports = { URLS, signInUrl };
