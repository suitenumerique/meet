// The two pages of the sign-in popup, run against their real markup.
//
// Whoever gets a signed-in user to complete the sign-in with a transit token
// receives a token for that user. These tests pin down that the pages only
// ever take a transit token from the add-on that opened them, and that a
// sign-in that fails there is reported as such, not as the user giving up.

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

// Gives the modules under src/ the browser globals of a page. `responses` is
// what the backend answers, see fakeFetch().
function openPage(
  name,
  { address = "", config, responses = [[200, { status: "ok" }]] } = {},
) {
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
  const requests = fakeFetch(responses);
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

// Takes the globals of the last page away again.
function afterEachPage() {
  if (!saved) return;
  for (const [key, descriptor] of Object.entries(saved)) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
  saved = null;
}

afterEach(afterEachPage);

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
      page.document.querySelector("progress").getAttribute("aria-label"),
      "Loading...",
    );
  });
});

describe("both pages", () => {
  for (const name of ["transit", "success"]) {
    it(`${name}: says it is loading to who cannot see the spinner`, () => {
      const { document } = new JSDOM(html(name)).window;

      // The native element, which needs no role: no value means "busy".
      const progress = document.querySelector("progress");
      assert.equal(progress.hasAttribute("value"), false);
      assert.equal(progress.dataset.i18nAria, "app.loading");
      // What is drawn is for the eye only.
      for (const drawing of document.querySelectorAll("svg")) {
        assert.ok(drawing.closest("[aria-hidden=true]"));
      }
      assert.equal(document.querySelector("[role=progressbar]"), null);
    });

    it(`${name}: carries no style of its own`, () => {
      const { document } = new JSDOM(html(name)).window;
      assert.equal(document.querySelector("[style], style"), null);
    });
  }

  it("only spin for who has not asked for less motion", () => {
    const css = fs.readFileSync(
      path.resolve(__dirname, "../src/styles/spinner.css"),
      "utf8",
    );
    const animated = css.indexOf("animation:");
    assert.ok(
      animated > css.indexOf("(prefers-reduced-motion: no-preference)"),
    );
    assert.equal(css.indexOf("animation:", animated + 1), -1);
    // The spinner is hidden with the hidden attribute, which its own
    // display would override.
    assert.match(css, /\.spinner-container\[hidden\] \{\s+display: none;/);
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
    // Nothing to report: the address is the one the sign-in came back to.
    assert.equal(page.window.location.href, `${PAGES_URL}/success.html`);
    assert.equal(page.document.getElementById("failure-msg").hidden, true);
  });

  it("exchanges nothing it was not left by the add-on", async (t) => {
    t.mock.method(console, "error", () => {});
    const page = openPage("success", {
      address: "?transit_token=stolen#stolen",
    });

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    assert.equal(page.requests.length, 0);
    assert.equal(page.window.sessionStorage.length, 0);
    assert.equal(page.document.getElementById("failure-msg").hidden, false);
  });

  it("tells the user to close the window when it cannot do it itself", async () => {
    const page = openPage("success");
    page.window.sessionStorage.setItem("transitToken", "token");

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    const message = page.document.getElementById("close-msg");
    assert.equal(message.hidden, false);
    assert.match(message.textContent, /close it manually/);
    assert.equal(
      page.document.querySelector(".spinner-container").hidden,
      true,
    );
    assert.equal(page.document.getElementById("failure-msg").hidden, true);
  });
});

describe("success page, when the sign-in cannot be completed", () => {
  // Runs the page against a backend answering `response` to the exchange.
  async function fail(t, response) {
    t.mock.method(console, "error", () => {});
    const page = openPage("success", { responses: [response] });
    page.window.sessionStorage.setItem("transitToken", "to/ken+1");
    page.document.cookie = "csrftoken=csrf";

    loadFresh("success/success.js", WEB_BUILD);
    await settled();
    return page;
  }

  it("stays open and says so, rather than close like a user giving up", async (t) => {
    const page = await fail(t, [500, {}]);

    assert.equal(page.requests.length, 1);
    assert.equal(page.closed, 0);
    const message = page.document.getElementById("failure-msg");
    assert.equal(message.hidden, false);
    assert.equal(message.getAttribute("role"), "alert");
    assert.equal(
      message.textContent,
      "Sign-in could not be completed. You can close this window and try again.",
    );
    assert.equal(
      page.document.querySelector(".spinner-container").hidden,
      true,
    );
    assert.equal(page.document.getElementById("close-msg").hidden, true);
    // The transit token is gone all the same: it is tried once.
    assert.equal(page.window.sessionStorage.length, 0);
  });

  it("tells the add-on why, in words it understands", async (t) => {
    const { failureReason } = loadFresh("common/signInFailure.js");
    const cases = [
      // The backend no longer knows the transit token, or its session.
      [[400, { detail: "Invalid or expired transit token." }], "expired"],
      [[404, { detail: "Session not found." }], "expired"],
      // The Meet session did not make it to the request, or the server broke.
      [[401, {}], "failed"],
      [[403, {}], "failed"],
      [[500, {}], "failed"],
      [[502, {}], "failed"],
      [
        new TypeError("NetworkError when attempting to fetch resource."),
        "failed",
      ],
    ];
    for (const [response, reason] of cases) {
      const page = await fail(t, response);
      const address = page.window.location.href;

      assert.equal(
        address,
        `${BASE_URL}/addons/thunderbird/success.html#${reason}`,
      );
      assert.equal(failureReason(address), reason);
      assert.equal(page.closed, 0);
      t.mock.restoreAll();
      afterEachPage();
    }
  });

  it("reports a window the add-on did not prepare as a failure too", async (t) => {
    t.mock.method(console, "error", () => {});
    const page = openPage("success");

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    assert.equal(page.requests.length, 0);
    assert.equal(page.closed, 0);
    assert.equal(page.window.location.hash, "#failed");
  });

  it("says it in the user's language", async (t) => {
    t.mock.method(console, "error", () => {});
    const page = openPage("success", { responses: [[500, {}]] });
    Object.defineProperty(page.window.navigator, "language", {
      value: "fr-FR",
    });
    page.window.sessionStorage.setItem("transitToken", "token");

    loadFresh("success/success.js", WEB_BUILD);
    await settled();

    assert.equal(
      page.document.getElementById("failure-msg").textContent,
      "La connexion n'a pas pu aboutir. Vous pouvez fermer cette fenêtre et réessayer.",
    );
  });
});
