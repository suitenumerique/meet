// The two pages of the sign-in popup, run against their real markup.
//
// Whoever gets a signed-in user to complete the sign-in with a transit token
// receives a token for that user. These tests pin down that the pages only
// ever take a transit token from the add-on that opened them.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { afterEach, describe, it } = require("node:test");
const vm = require("node:vm");

const { JSDOM } = require("jsdom");

const { BASE_URL, fakeFetch, loadFresh } = require("./helpers");

const PAGES_URL = `${BASE_URL}/addons/thunderbird`;
const html = (name) =>
  fs.readFileSync(path.resolve(__dirname, `../src/${name}/${name}.html`), {
    encoding: "utf8",
  });

// The pages are built without a base URL: they talk to their own origin.
const WEB_BUILD = { THUNDERBIRD_BASE_URL: "" };

const GLOBALS = ["window", "document", "navigator", "sessionStorage", "fetch"];
let saved = null;

// Gives the modules under src/ the browser globals of a page.
function openPage(name, { address = "", config } = {}) {
  const dom = new JSDOM(html(name), {
    url: `${PAGES_URL}/${name}.html${address}`,
  });
  const { window } = dom;
  if (config) window.__APP_CONFIG__ = config;

  const page = {
    window,
    document: window.document,
    closed: 0,
    navigations: [],
  };
  window.close = () => {
    page.closed += 1;
  };
  const requests = fakeFetch([[200, { status: "ok" }]]);
  page.requests = requests.calls;

  saved = Object.fromEntries(
    GLOBALS.map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  );
  const globals = {
    window,
    document: window.document,
    navigator: window.navigator,
    sessionStorage: window.sessionStorage,
    fetch: requests.fetch,
  };
  for (const [key, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, key, { value, configurable: true });
  }
  return page;
}

afterEach(() => {
  if (!saved) return;
  for (const [key, descriptor] of Object.entries(saved)) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
  saved = null;
});

// Lets the page's script, which is asynchronous, run to its end.
const settled = async () => {
  for (let turn = 0; turn < 5; turn += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

describe("transit page", () => {
  it("declares itself the way the add-on expects", () => {
    const { TRANSIT_PAGE_MARKER } = loadFresh("common/transitWindow.js");
    const { document } = new JSDOM(html("transit")).window;

    assert.equal(
      document.querySelector('meta[name="meet-addon-page"]').content,
      TRANSIT_PAGE_MARKER,
    );
  });

  it("does nothing with what its address carries", async () => {
    const address = "?transit_token=stolen#stolen";
    const page = openPage("transit", { address });

    loadFresh("transit/transit.js", WEB_BUILD);
    await settled();

    assert.equal(page.window.sessionStorage.length, 0);
    assert.equal(
      page.window.location.href,
      `${PAGES_URL}/transit.html${address}`,
    );
    assert.equal(page.requests.length, 0);
  });

  it("ignores what another window sends it", async () => {
    const page = openPage("transit");

    loadFresh("transit/transit.js", WEB_BUILD);
    await settled();
    page.window.dispatchEvent(
      new page.window.MessageEvent("message", {
        data: "stolen",
        origin: "https://evil.example",
      }),
    );
    await settled();

    assert.equal(page.window.sessionStorage.length, 0);
    assert.equal(page.requests.length, 0);
  });

  it("is named and labelled for the deployment and the user's language", async () => {
    const page = openPage("transit", { config: { APP_NAME: "Visio" } });

    loadFresh("transit/transit.js", WEB_BUILD);
    await settled();

    assert.equal(page.document.title, "Visio");
    // jsdom's browser speaks en-US.
    assert.equal(page.document.documentElement.lang, "en");
    assert.equal(
      page.document
        .querySelector("[role=progressbar]")
        .getAttribute("aria-label"),
      "Loading...",
    );
  });
});

describe("the script the add-on runs in the transit page", () => {
  // Thunderbird sends the function as text and runs it in the page: here,
  // from its text too, with nothing of this file's scope within reach.
  function inject(document, ...args) {
    const { startSignIn } = loadFresh("common/transitWindow.js");
    const page = { stored: new Map(), navigations: [] };
    const context = {
      document,
      sessionStorage: { setItem: (key, value) => page.stored.set(key, value) },
      window: { location: { assign: (url) => page.navigations.push(url) } },
    };
    page.result = vm.runInNewContext(
      `(${startSignIn.toString()})(...${JSON.stringify(args)})`,
      context,
    );
    return page;
  }

  const ARGS = [
    "thunderbird-transit",
    "transitToken",
    "to/ken+1",
    `${BASE_URL}/api/v1.0/authenticate/?returnTo=x`,
  ];

  it("stores the token for the success page and starts the sign-in", () => {
    const page = inject(new JSDOM(html("transit")).window.document, ...ARGS);

    assert.equal(page.result, true);
    assert.deepEqual([...page.stored], [["transitToken", "to/ken+1"]]);
    assert.deepEqual(page.navigations, [ARGS[3]]);
  });

  it("leaves any other page alone", () => {
    for (const other of [
      html("success"),
      // What the deployment answers where the add-on's pages are not served.
      "<!doctype html><title>Meet</title><div id=root></div>",
      '<meta name="meet-addon-page" content="something-else">',
    ]) {
      const page = inject(new JSDOM(other).window.document, ...ARGS);

      assert.equal(page.result, false);
      assert.equal(page.stored.size, 0);
      assert.deepEqual(page.navigations, []);
    }
  });
});

describe("success page", () => {
  it("exchanges the token the add-on left in this window, then closes", async () => {
    const page = openPage("success");
    page.window.sessionStorage.setItem("transitToken", "to/ken+1");
    page.document.cookie = "csrftoken=csrf-of-the-meet-session";

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    assert.equal(page.requests.length, 1);
    const [{ url, options }] = page.requests;
    assert.equal(url, `${BASE_URL}/api/v1.0/addons/sessions/exchange/`);
    assert.equal(options.method, "POST");
    assert.equal(options.credentials, "include");
    assert.equal(options.headers["X-CSRFToken"], "csrf-of-the-meet-session");
    assert.deepEqual(JSON.parse(options.body), { transit_token: "to/ken+1" });
    // A transit token is used once.
    assert.equal(page.window.sessionStorage.length, 0);
    assert.equal(page.closed, 1);
  });

  it("exchanges nothing it was not left by the add-on", async () => {
    const page = openPage("success", {
      address: "?transit_token=stolen#stolen",
    });

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    assert.equal(page.requests.length, 0);
    assert.equal(page.closed, 1);
  });

  it("tells the user to close the window when it cannot do it itself", async () => {
    const page = openPage("success");
    page.window.sessionStorage.setItem("transitToken", "token");

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    const message = page.document.getElementById("close-msg");
    assert.equal(message.style.display, "block");
    assert.match(message.textContent, /close it manually/);
  });
});
