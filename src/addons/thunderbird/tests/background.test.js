// The background script, loaded whole and run against stand-ins for
// Thunderbird, the backend and the privileged script: what the user ends up
// being told, and what ends up being opened.

const assert = require("node:assert/strict");
const { afterEach, describe, it } = require("node:test");

const { BASE_URL, fakeFetch, fakeStorage, loadFresh } = require("./helpers");
const { NOT_ROOMS, ROOM, ROOMS } = require("./roomAddresses");

const PAGES_URL = `${BASE_URL}/addons/thunderbird`;

const session = [201, { transit_token: "to/ken+1", csrf_token: "csrf" }];
const pending = [202, { state: "pending" }];
const authenticated = [
  200,
  { state: "authenticated", access_token: "jwt", expires_in: 7200 },
];
const room = [201, { url: ROOM }];

afterEach(() => {
  delete globalThis.browser;
  delete globalThis.fetch;
});

// Lets what is pending run, without moving the clock.
const settled = async () => {
  for (let turn = 0; turn < 20; turn += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

/**
 * Starts the background script.
 *
 * `responses` is what the backend answers, in order. `popup` is what
 * Thunderbird says of the sign-in popup each time it is asked: the address
 * of its page, or "closed".
 */
async function start({ responses = [], stored = {}, popup = [] } = {}) {
  const calls = {
    configured: [],
    results: [],
    opened: [],
    popups: 0,
    closedPopups: 0,
  };
  const listeners = {};
  const answers = [...popup];
  const { fetch, calls: requests } = fakeFetch(responses);
  globalThis.fetch = fetch;
  globalThis.browser = {
    i18n: { getUILanguage: () => "en-US" },
    runtime: { onStartup: { addListener() {} } },
    storage: { session: fakeStorage(stored) },
    meetingLink: {
      configure: async (options) => calls.configured.push(options),
      applyResult: async (id, result) => calls.results.push([id, result]),
      onAddRequested: { addListener: (listener) => (listeners.add = listener) },
      onJoinRequested: {
        addListener: (listener) => (listeners.join = listener),
      },
    },
    windows: {
      openDefaultBrowser: (url) => calls.opened.push(url),
      create: async () => {
        calls.popups += 1;
        return { id: 7, tabs: [{ id: 3 }] };
      },
      get: async (id) => {
        const answer = answers.length > 1 ? answers.shift() : answers[0];
        if (answer === "closed") throw new Error(`Invalid window ID: ${id}`);
        return { id, tabs: [{ id: 3, url: answer }] };
      },
      remove: async () => {
        calls.closedPopups += 1;
      },
    },
    tabs: {
      get: async () => ({
        status: "complete",
        url: `${PAGES_URL}/transit.html`,
      }),
    },
    scripting: { executeScript: async () => [{ result: true }] },
  };

  loadFresh("background/background.js");
  await settled();
  const storage = globalThis.browser.storage.session;
  return { calls, listeners, requests, storage };
}

const aSession = {
  meetSession: {
    access_token: "stored",
    expiresAt: new Date(Date.now() + 3600 * 1000).toISOString(),
  },
};

describe("background script", () => {
  it("tells the privileged script which deployment and which labels", async () => {
    const { calls } = await start();

    assert.equal(calls.configured.length, 1);
    assert.equal(calls.configured[0].baseUrl, BASE_URL);
    assert.deepEqual(calls.configured[0].labels, {
      add: "Add a LaSuite Meet link",
      adding: "Adding…",
      added: "Meeting link inserted successfully",
      join: "Join",
      error: "An error occurred. Please try again.",
    });
  });

  it("opens a room in the browser, the way the web application writes it", async () => {
    const { calls, listeners } = await start();

    for (const [written, opened] of ROOMS) {
      listeners.join(written);
      assert.deepEqual(calls.opened.splice(0), [opened], written);
    }
  });

  it("opens nothing else, whatever the privileged script hands over", async (t) => {
    const refusals = t.mock.method(console, "error", () => {});
    const { calls, listeners } = await start();

    for (const address of [...NOT_ROOMS, undefined, null, {}]) {
      listeners.join(address);
    }

    assert.deepEqual(calls.opened, []);
    assert.equal(refusals.mock.callCount(), NOT_ROOMS.length + 3);
  });

  it("creates a room with the stored token and hands its link over", async () => {
    const telephony = {
      enabled: true,
      phone_number: "+33123456789",
      pin_code: "1234567890",
      default_country: "FR",
    };
    const { calls, listeners, requests } = await start({
      stored: aSession,
      responses: [[201, { url: ROOM, telephony }]],
    });

    await listeners.add("request-1");

    assert.equal(requests.length, 1);
    assert.equal(requests[0].options.headers.Authorization, "Bearer stored");
    assert.equal(calls.popups, 0);
    const [[id, result]] = calls.results;
    assert.equal(id, "request-1");
    assert.equal(result.ok, true);
    assert.equal(result.url, ROOM);
    assert.ok(result.details.includes(ROOM));
    assert.ok(result.details.includes("(FR) +33 1 23 45 67 89"));
    assert.ok(result.details.includes("Code 123 456 7890#"));
  });

  it("hands over no link the backend did not make the address of a room", async (t) => {
    const errors = t.mock.method(console, "error", () => {});
    for (const url of [
      `${BASE_URL}//abc-defg-hij`,
      `${BASE_URL}/meet/abc-defg-hij`,
      "https://other.example.org/abc-defg-hij",
      undefined,
    ]) {
      const { calls, listeners } = await start({
        stored: aSession,
        responses: [[201, { url }]],
      });

      await listeners.add("request-1");

      assert.deepEqual(calls.results, [
        [
          "request-1",
          { ok: false, error: "An error occurred. Please try again." },
        ],
      ]);
      // What is wrong is for whoever runs the deployment: in the console.
      const [, reason] = errors.mock.calls.at(-1).arguments;
      assert.match(reason.message, /APPLICATION_BASE_URL/);
    }
  });

  it("signs in when it has no token, then creates the room", async () => {
    const { calls, listeners, requests, storage } = await start({
      responses: [session, authenticated, room],
    });

    await listeners.add("request-1");

    assert.equal(calls.popups, 1);
    assert.equal(calls.closedPopups, 1);
    assert.equal(requests.at(-1).options.headers.Authorization, "Bearer jwt");
    assert.equal(calls.results[0][1].url, ROOM);
    assert.equal(storage.data.meetSession.access_token, "jwt");
  });

  it("signs in again when the backend refuses the stored token", async () => {
    const { calls, listeners, storage } = await start({
      stored: aSession,
      responses: [[401, {}], session, authenticated, room],
    });

    await listeners.add("request-1");

    assert.equal(calls.popups, 1);
    assert.equal(calls.results[0][1].ok, true);
    assert.equal(storage.data.meetSession.access_token, "jwt");
  });
});

describe("background script, when the sign-in gives no session", () => {
  // The errors are expected, and logged for whoever looks at the console.
  const quiet = (t) => t.mock.method(console, "error", () => {});

  it("says a sign-in the page could not complete took too long, or failed", async (t) => {
    quiet(t);
    const cases = [
      ["expired", "Sign-in took too long. Please try again."],
      ["failed", "Sign-in could not be completed. Please try again."],
    ];
    for (const [reason, message] of cases) {
      const { calls, listeners, storage } = await start({
        responses: [session, pending],
        popup: [`${PAGES_URL}/success.html#${reason}`],
      });

      await listeners.add("request-1");

      assert.deepEqual(calls.results, [
        ["request-1", { ok: false, error: message }],
      ]);
      // The page left the popup open for the add-on to close.
      assert.equal(calls.closedPopups, 1);
      assert.deepEqual(storage.data, {});
    }
  });

  it("says a popup the user closed was a cancelled sign-in", async (t) => {
    quiet(t);
    t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
    const { calls, listeners } = await start({
      responses: [session, pending],
      popup: [`${PAGES_URL}/transit.html`, undefined, "closed"],
    });

    const done = listeners.add("request-1");
    for (let second = 0; second < 6 && !calls.results.length; second += 1) {
      await settled();
      t.mock.timers.tick(1000);
    }
    await done;

    assert.deepEqual(calls.results, [
      ["request-1", { ok: false, error: "Sign-in was cancelled." }],
    ]);
  });

  it("says a sign-in nobody completes took too long", async (t) => {
    quiet(t);
    t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
    const { calls, listeners } = await start({
      responses: [session, pending],
      // On the identity provider's pages, whose address the add-on cannot see.
      popup: [undefined],
    });

    const done = listeners.add("request-1");
    for (let second = 0; second < 185 && !calls.results.length; second += 1) {
      await settled();
      t.mock.timers.tick(1000);
    }
    await done;

    assert.deepEqual(calls.results, [
      [
        "request-1",
        { ok: false, error: "Sign-in took too long. Please try again." },
      ],
    ]);
    assert.equal(calls.closedPopups, 1);
  });

  it("opens one popup for the events that ask at the same time", async (t) => {
    quiet(t);
    const { calls, listeners } = await start({
      responses: [session, pending],
      popup: [`${PAGES_URL}/success.html#failed`],
    });

    await Promise.all([listeners.add("request-1"), listeners.add("request-2")]);

    assert.equal(calls.popups, 1);
    assert.deepEqual(
      calls.results.map(([id, result]) => [id, result.ok]),
      [
        ["request-1", false],
        ["request-2", false],
      ],
    );
  });
});
