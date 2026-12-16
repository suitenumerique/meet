const { URLS, signInUrl } = require("./urls");
const { TRANSIT_TOKEN_KEY } = require("./transitToken");
const { defaultTiming } = require("./timing");

const POPUP_HEIGHT = 700;
const POPUP_WIDTH = 480;

const PAGE_LOAD_INTERVAL_MS = 100;
const PAGE_LOAD_TIMEOUT_MS = 20 * 1000;

// What transit.html declares itself as, see its <meta> element.
const TRANSIT_PAGE_MARKER = "thunderbird-transit";

/**
 * Hands the transit token to transit.html and sends it on to the sign-in.
 *
 * Runs inside that page, as a content script of this add-on. Thunderbird
 * serialises the function, so it can only use its arguments.
 */
function startSignIn(marker, storageKey, transitToken, nextUrl) {
  const declared = document.querySelector('meta[name="meet-addon-page"]');
  if (declared?.content !== marker) {
    return false;
  }
  sessionStorage.setItem(storageKey, transitToken);
  window.location.assign(nextUrl);
  return true;
}

async function waitForTransitPage(tabId, timing) {
  const deadline = timing.now() + PAGE_LOAD_TIMEOUT_MS;
  while (timing.now() < deadline) {
    const tab = await browser.tabs.get(tabId);
    if (tab.status === "complete" && tab.url === URLS.transitPage) {
      return;
    }
    await timing.sleep(PAGE_LOAD_INTERVAL_MS);
  }
  throw new Error(`${URLS.transitPage} did not load`);
}

/**
 * Opens the sign-in popup on transit.html and starts the sign-in there.
 *
 * The transit token never travels in a URL. Whoever gets a signed-in user to
 * complete the sign-in with a transit token receives a token for that user,
 * so the pages must only take one from this add-on: it is injected into the
 * page the add-on opened itself, the counterpart of the message the Outlook
 * add-in sends to the dialog it opened. A link to transit.html does nothing.
 */
async function openTransitWindow(transitToken, timing = defaultTiming) {
  const popup = await browser.windows.create({
    url: URLS.transitPage,
    type: "popup",
    height: POPUP_HEIGHT,
    width: POPUP_WIDTH,
    // success.js closes the popup once the session is ready.
    allowScriptsToClose: true,
    // By default Thunderbird sends links to another site to the system
    // browser. Signing in goes through the identity provider, often several
    // sites: keep every step in this window.
    linkHandler: "relaxed",
  });

  const handle = {
    isOpen: () =>
      browser.windows.get(popup.id).then(
        () => true,
        () => false,
      ),
    close: () => browser.windows.remove(popup.id).catch(() => {}),
  };

  try {
    const [tab] = popup.tabs?.length
      ? popup.tabs
      : await browser.tabs.query({ windowId: popup.id });
    await waitForTransitPage(tab.id, timing);

    const [injection] = await browser.scripting.executeScript({
      target: { tabId: tab.id },
      func: startSignIn,
      args: [TRANSIT_PAGE_MARKER, TRANSIT_TOKEN_KEY, transitToken, signInUrl()],
    });
    if (injection?.result !== true) {
      // The deployment answered with something else, its application for
      // instance, where the nginx rules of the add-on are missing.
      throw new Error(
        `${URLS.transitPage} is not the add-on's sign-in page: ` +
          "is it served by this deployment?",
      );
    }
  } catch (err) {
    await handle.close();
    throw err;
  }

  return handle;
}

module.exports = {
  openTransitWindow,
  startSignIn,
  PAGE_LOAD_INTERVAL_MS,
  PAGE_LOAD_TIMEOUT_MS,
  TRANSIT_PAGE_MARKER,
};
