const assert = require("node:assert/strict");
const { afterEach, describe, it } = require("node:test");

const {
  BASE_URL,
  fakeFetch,
  fakeStorage,
  fakeTiming,
  loadFresh,
} = require("./helpers");
const { NOT_ROOMS, ROOMS } = require("./roomAddresses");

afterEach(() => {
  delete globalThis.browser;
  delete globalThis.fetch;
});

describe("settings", () => {
  it("reads the base URL without the slashes it may end with", () => {
    for (const written of [BASE_URL, `${BASE_URL}/`, `${BASE_URL}///`]) {
      const settings = loadFresh("common/index.js", {
        THUNDERBIRD_BASE_URL: written,
      });
      assert.equal(settings.BASE_URL, BASE_URL, written);
    }
  });
});

describe("meetingLink", () => {
  it("returns the room's URL for the Location field", () => {
    const { buildLocationValue } = loadFresh("common/meetingLink.js");
    assert.equal(
      buildLocationValue({ url: `${BASE_URL}/abc-defg-hij` }),
      `${BASE_URL}/abc-defg-hij`,
    );
  });

  it("says what is wrong when the backend sends no usable link", () => {
    const { buildLocationValue } = loadFresh("common/meetingLink.js");
    assert.throws(() => buildLocationValue({}), /APPLICATION_BASE_URL/);
    assert.throws(() => buildLocationValue(null), /APPLICATION_BASE_URL/);
    for (const url of [
      "https://other.example.org/abc-defg-hij",
      // APPLICATION_BASE_URL set with a trailing slash, or with a path.
      `${BASE_URL}//abc-defg-hij`,
      `${BASE_URL}/meet/abc-defg-hij`,
    ]) {
      assert.throws(
        () => buildLocationValue({ url }),
        (err) =>
          err.message.startsWith(
            `The room's link, ${url}, is not the address of a room on ${BASE_URL}: `,
          ) && err.message.includes("APPLICATION_BASE_URL"),
        url,
      );
    }
  });

  it("writes the room's address the way the web application opens it", () => {
    const { buildLocationValue } = loadFresh("common/meetingLink.js");
    assert.equal(
      buildLocationValue({ url: `${BASE_URL}/abc-defg-hij/` }),
      `${BASE_URL}/abc-defg-hij`,
    );
  });

  it("tags the link with its source when tracking is on", () => {
    const { buildLocationValue } = loadFresh("common/meetingLink.js", {
      THUNDERBIRD_ENABLE_SOURCE_TRACKING: "true",
    });
    assert.equal(
      buildLocationValue({ url: `${BASE_URL}/abc-defg-hij` }),
      `${BASE_URL}/abc-defg-hij?from=thunderbird-addon`,
    );
  });

  it("reads the address of a room of its deployment, query and fragment kept", () => {
    const { roomUrl } = loadFresh("common/meetingLink.js");
    for (const [written, opened] of ROOMS) {
      assert.equal(roomUrl(written), opened, written);
    }
  });

  it("takes nothing else for a room, other pages of the deployment included", () => {
    const { roomUrl } = loadFresh("common/meetingLink.js");
    for (const address of [...NOT_ROOMS, undefined, null, 42, {}]) {
      assert.equal(roomUrl(address), null, String(address));
    }
  });

  it("names rooms the way the web application does", (t) => {
    const fs = require("node:fs");
    const path = require("node:path");
    const frontend = path.resolve(
      __dirname,
      "../../../frontend/src/features/rooms/utils/isRoomValid.ts",
    );
    if (!fs.existsSync(frontend)) {
      t.skip("the web application is not part of this checkout");
      return;
    }
    const [, pattern] = fs
      .readFileSync(frontend, "utf8")
      .match(/export const roomIdPattern = '([^']+)'/);

    // The background script, then the privileged script, which cannot share
    // code with it. If the web application changes how it names rooms, both
    // have to follow: they would refuse the links of the rooms they create.
    const { ROOM_ID_PATTERN } = loadFresh("common/meetingLink.js");
    assert.equal(ROOM_ID_PATTERN, pattern);
    const experiment = fs.readFileSync(
      path.resolve(
        __dirname,
        "../experiments/meeting-link/parent/ext-meeting-link.js",
      ),
      "utf8",
    );
    assert.ok(
      experiment.includes(String.raw`const ROOM_PATH = /^\/${pattern}\/?$/;`),
      "ROOM_PATH of the privileged script",
    );
  });
});

describe("timing", () => {
  const every = { intervalMs: 100, timeoutMs: 1000 };

  it("tries again until there is something to give back", async () => {
    const { repeatUntil } = loadFresh("common/timing.js");
    const timing = fakeTiming();
    const answers = [undefined, undefined, "done"];
    let attempts = 0;

    const result = await repeatUntil(
      async () => {
        attempts += 1;
        return answers.shift();
      },
      every,
      timing,
    );

    assert.equal(result, "done");
    assert.equal(attempts, 3);
    assert.deepEqual(timing.sleeps, [100, 100]);
  });

  it("gives back what is not undefined, false and null included", async () => {
    const { repeatUntil } = loadFresh("common/timing.js");
    for (const value of [false, null, 0, ""]) {
      const timing = fakeTiming();
      assert.equal(await repeatUntil(async () => value, every, timing), value);
      assert.deepEqual(timing.sleeps, []);
    }
  });

  it("gives up once the time is spent, without one more try", async () => {
    const { repeatUntil } = loadFresh("common/timing.js");
    const timing = fakeTiming();
    let attempts = 0;

    const result = await repeatUntil(
      async () => {
        attempts += 1;
      },
      every,
      timing,
    );

    assert.equal(result, undefined);
    assert.equal(attempts, 10);
    assert.equal(timing.now(), 1000);
  });

  it("stops on the first attempt that fails", async () => {
    const { repeatUntil } = loadFresh("common/timing.js");
    const timing = fakeTiming();
    let attempts = 0;

    await assert.rejects(
      repeatUntil(
        async () => {
          attempts += 1;
          if (attempts === 2) throw new Error("broken");
        },
        every,
        timing,
      ),
      /broken/,
    );
    assert.equal(attempts, 2);
    assert.deepEqual(timing.sleeps, [100]);
  });
});

describe("meetingDetails", () => {
  const LINK = `${BASE_URL}/abc-defg-hij`;
  const telephony = {
    enabled: true,
    phone_number: "+33123456789",
    pin_code: "1234567890",
    default_country: "FR",
  };

  const load = async (language = "en", env) => {
    const details = loadFresh("common/meetingDetails.js", env);
    // The instance meetingDetails.js takes its texts from.
    await require("../src/common/i18n").initI18n(language);
    return details;
  };

  it("gives the link alone where the deployment has no telephony", async () => {
    const { SEPARATOR, buildMeetingDetails } = await load();
    assert.deepEqual(buildMeetingDetails({ url: LINK }, LINK), [
      SEPARATOR,
      "Join the LaSuite Meet meeting",
      "",
      LINK,
      SEPARATOR,
    ]);
  });

  it("adds the number to dial and the PIN code", async () => {
    const { SEPARATOR, buildMeetingDetails } = await load();
    assert.deepEqual(buildMeetingDetails({ url: LINK, telephony }, LINK), [
      SEPARATOR,
      "Join the LaSuite Meet meeting",
      "",
      LINK,
      "",
      "Or call in (audio only)",
      "(FR) +33 1 23 45 67 89",
      "Code 123 456 7890#",
      SEPARATOR,
    ]);
  });

  it("is written in the language of Thunderbird's interface", async () => {
    const fr = await load("fr-FR");
    assert.deepEqual(
      fr.buildMeetingDetails({ url: LINK, telephony }, LINK).slice(1, -1),
      [
        "Rejoindre la réunion LaSuite Meet",
        "",
        LINK,
        "",
        "Ou appelez (audio uniquement)",
        "(FR) +33 1 23 45 67 89",
        "Code 123 456 7890#",
      ],
    );

    const de = await load("de", { THUNDERBIRD_APP_NAME: "Visio" });
    const german = require("../src/locales/de/translation.json");
    assert.deepEqual(
      de.buildMeetingDetails({ url: LINK, telephony }, LINK).slice(1, 6),
      [
        "An der Visio-Besprechung teilnehmen",
        "",
        LINK,
        "",
        german.meeting_message.phone_only,
      ],
    );
  });

  it("writes the link it is given, the one that goes to the Location", async () => {
    const { buildMeetingDetails } = await load();
    const tagged = `${LINK}?from=thunderbird-addon`;
    assert.equal(buildMeetingDetails({ url: LINK }, tagged)[3], tagged);
  });

  it("leaves the phone out when the number or the PIN is missing", async () => {
    const { buildMeetingDetails } = await load();
    for (const incomplete of [
      { ...telephony, pin_code: null },
      { ...telephony, pin_code: "" },
      { ...telephony, phone_number: null },
      { ...telephony, phone_number: "  " },
      { ...telephony, enabled: false },
      {},
      null,
    ]) {
      assert.equal(
        buildMeetingDetails({ url: LINK, telephony: incomplete }, LINK).length,
        5,
        JSON.stringify(incomplete),
      );
    }
  });

  it("names the country only when it is given as a country code", async () => {
    const { buildMeetingDetails } = await load();
    const phoneLine = (country) =>
      buildMeetingDetails(
        { url: LINK, telephony: { ...telephony, default_country: country } },
        LINK,
      )[6];
    assert.equal(phoneLine("fr"), "(FR) +33 1 23 45 67 89");
    assert.equal(phoneLine("US"), "(US) +33 1 23 45 67 89");
    assert.equal(phoneLine(null), "+33 1 23 45 67 89");
    assert.equal(phoneLine("France"), "+33 1 23 45 67 89");
  });

  it("shows a French number the way the web app does", async () => {
    const { formatPhoneNumber } = await load();
    assert.equal(formatPhoneNumber("+33123456789", "FR"), "+33 1 23 45 67 89");
    assert.equal(
      formatPhoneNumber(" +33 1 23 45 67 89 ", "US"),
      "+33 1 23 45 67 89",
    );
    assert.equal(formatPhoneNumber("0123456789", "FR"), "+33 1 23 45 67 89");
    assert.equal(
      formatPhoneNumber("01.23.45.67.89", "FR"),
      "+33 1 23 45 67 89",
    );
  });

  it("shows any other number as the deployment configured it", async () => {
    const { formatPhoneNumber } = await load();
    assert.equal(formatPhoneNumber("0123456789", "US"), "0123456789");
    assert.equal(formatPhoneNumber("+1-555-0100", "US"), "+1-555-0100");
    assert.equal(
      formatPhoneNumber("  +44 20  7946 0958\n", "GB"),
      "+44 20 7946 0958",
    );
    assert.equal(
      formatPhoneNumber("+33 (0)1 23 45 67 89", "FR"),
      "+33 (0)1 23 45 67 89",
    );
    assert.equal(formatPhoneNumber(null, "FR"), "");
    assert.equal(formatPhoneNumber(undefined), "");
  });

  it("writes the PIN as typed on a keypad", async () => {
    const { formatPinCode } = await load();
    assert.equal(formatPinCode("1234567890"), "123 456 7890#");
    assert.equal(formatPinCode(1234567890), "123 456 7890#");
    assert.equal(formatPinCode(" 123 456 7890 "), "123 456 7890#");
    assert.equal(formatPinCode("123456"), "123456#");
    assert.equal(formatPinCode(""), "");
    assert.equal(formatPinCode(null), "");
    assert.equal(formatPinCode(undefined), "");
  });

  it("frames the block with the lines the Outlook add-in looks for", async () => {
    // src/addons/outlook/src/common/meetingDetector.js: /─{10,}/
    const { SEPARATOR } = await load();
    assert.match(SEPARATOR, /^─{10,}$/);
  });
});

describe("i18n", () => {
  const label = async (language, env) => {
    const { initI18n, t } = loadFresh("common/i18n.js", env);
    await initI18n(language);
    return t("meeting.add_link");
  };

  it("labels the control in the language of Thunderbird's interface", async () => {
    assert.equal(await label("fr"), "Ajouter un lien LaSuite Meet");
    assert.equal(await label("fr-FR"), "Ajouter un lien LaSuite Meet");
    assert.equal(await label("en-US"), "Add a LaSuite Meet link");
    assert.equal(await label("de"), "LaSuite Meet-Link hinzufügen");
  });

  it("falls back to French for a language it is not translated in", async () => {
    assert.equal(await label("es-ES"), "Ajouter un lien LaSuite Meet");
  });

  it("names the deployment the add-on was built for", async () => {
    assert.equal(
      await label("fr", { THUNDERBIRD_APP_NAME: "Visio" }),
      "Ajouter un lien Visio",
    );
  });

  it("has the same keys in every language", () => {
    const keys = (value, prefix = "") =>
      Object.entries(value).flatMap(([key, child]) =>
        typeof child === "object"
          ? keys(child, `${prefix}${key}.`)
          : [`${prefix}${key}`],
      );
    const [fr, en, de] = ["fr", "en", "de"].map((language) =>
      keys(require(`../src/locales/${language}/translation.json`)).sort(),
    );
    assert.deepEqual(en, fr);
    assert.deepEqual(de, fr);
  });
});

describe("session", () => {
  const token = {
    access_token: "abc",
    expires_in: 7200,
    state: "authenticated",
  };

  it("stores the token and gives it back while it is valid", async () => {
    const storage = fakeStorage();
    globalThis.browser = { storage: { session: storage } };
    const { saveSession, loadSession } = loadFresh("common/session.js");

    await saveSession(token);
    const session = await loadSession();
    assert.equal(session.access_token, "abc");
    assert.ok(Date.parse(session.expiresAt) > Date.now());
  });

  it("keeps the token in memory, never on disk", async () => {
    const memory = fakeStorage();
    const disk = fakeStorage();
    globalThis.browser = { storage: { session: memory, local: disk } };
    const { saveSession } = loadFresh("common/session.js");

    await saveSession(token);

    assert.equal(memory.data.meetSession.access_token, "abc");
    assert.deepEqual(disk.data, {});
  });

  it("refuses to store a session without a token", async () => {
    globalThis.browser = { storage: { session: fakeStorage() } };
    const { saveSession } = loadFresh("common/session.js");
    await assert.rejects(saveSession({ state: "pending" }), /access_token/);
  });

  it("forgets an expired token", async () => {
    const storage = fakeStorage({
      meetSession: {
        ...token,
        expiresAt: new Date(Date.now() - 1000).toISOString(),
      },
    });
    globalThis.browser = { storage: { session: storage } };
    const { loadSession } = loadFresh("common/session.js");

    assert.equal(await loadSession(), null);
    assert.deepEqual(storage.data, {});
  });

  it("does not hand out a token about to expire", async () => {
    const storage = fakeStorage({
      meetSession: {
        ...token,
        expiresAt: new Date(Date.now() + 5000).toISOString(),
      },
    });
    globalThis.browser = { storage: { session: storage } };
    const { loadSession } = loadFresh("common/session.js");
    assert.equal(await loadSession(), null);
  });

  it("fails closed when the backend sent no expiry", async () => {
    const storage = fakeStorage();
    globalThis.browser = { storage: { session: storage } };
    const { saveSession, loadSession } = loadFresh("common/session.js");

    await saveSession({ access_token: "abc" });
    assert.equal(await loadSession(), null);
    assert.deepEqual(storage.data, {});
  });
});

describe("api", () => {
  it("opens and polls the add-on session with the cookie and the CSRF token", async () => {
    const { fetch, calls } = fakeFetch([[201, { csrf_token: "csrf" }]]);
    globalThis.fetch = fetch;
    const api = loadFresh("common/api.js");

    await api.initSession();
    await api.pollSession("csrf");

    assert.equal(calls[0].url, `${BASE_URL}/api/v1.0/addons/sessions/init/`);
    assert.equal(calls[0].options.method, "POST");
    assert.equal(calls[0].options.credentials, "include");
    assert.equal(calls[1].url, `${BASE_URL}/api/v1.0/addons/sessions/poll/`);
    assert.equal(calls[1].options.credentials, "include");
    assert.equal(calls[1].options.headers["X-CSRFToken"], "csrf");
  });

  it("creates a room with the token and without cookies", async () => {
    const { fetch, calls } = fakeFetch([[201, { url: "https://x/abc" }]]);
    globalThis.fetch = fetch;
    const api = loadFresh("common/api.js");

    const room = await api.createRoom({ access_token: "jwt" });

    assert.deepEqual(room, { url: "https://x/abc" });
    assert.equal(calls[0].url, `${BASE_URL}/external-api/v1.0/rooms/`);
    assert.equal(calls[0].options.headers.Authorization, "Bearer jwt");
    assert.equal(calls[0].options.credentials, "omit");
  });

  it("gives up on a request that hangs", async () => {
    const { fetch, calls } = fakeFetch([[201, {}]]);
    globalThis.fetch = fetch;
    const api = loadFresh("common/api.js");

    await api.initSession();

    const { signal } = calls[0].options;
    assert.ok(signal instanceof AbortSignal);
    // Before Thunderbird suspends an idle background script, at 30 seconds.
    assert.ok(api.REQUEST_TIMEOUT_MS < 30000);
  });

  it("reports the HTTP status of a refused request", async () => {
    const { fetch } = fakeFetch([[401, { detail: "nope" }]]);
    globalThis.fetch = fetch;
    const api = loadFresh("common/api.js");

    await assert.rejects(api.createRoom({ access_token: "jwt" }), (err) => {
      assert.ok(err instanceof api.HttpError);
      assert.equal(err.status, 401);
      return true;
    });
  });
});

describe("signIn", () => {
  const pending = [202, { state: "pending" }];
  const authenticated = [
    200,
    { state: "authenticated", access_token: "jwt", expires_in: 7200 },
  ];

  // A popup that stays open for `openFor` turns. `failures` is what its page
  // says, turn after turn, about a sign-in it could not complete.
  function fakePopup(openFor = Infinity, failures = []) {
    const popup = { checks: 0, closed: false };
    popup.state = async () => {
      popup.checks += 1;
      return {
        open: popup.checks <= openFor,
        failure: failures[popup.checks - 1] ?? null,
      };
    };
    popup.close = async () => {
      popup.closed = true;
    };
    return popup;
  }

  it("polls until the user has signed in", async () => {
    const { fetch, calls } = fakeFetch([pending, pending, authenticated]);
    globalThis.fetch = fetch;
    const { waitForSession } = loadFresh("common/signIn.js");
    const popup = fakePopup();

    const session = await waitForSession("csrf", popup, fakeTiming());

    assert.equal(session.access_token, "jwt");
    assert.equal(calls.length, 3);
    // One extension API call per turn is what keeps the event page alive.
    assert.equal(popup.checks, 2);
  });

  it("still gets the session when the popup closed itself just before", async () => {
    const { fetch } = fakeFetch([pending, pending, authenticated]);
    globalThis.fetch = fetch;
    const { waitForSession } = loadFresh("common/signIn.js");

    const session = await waitForSession("csrf", fakePopup(0), fakeTiming());

    assert.equal(session.access_token, "jwt");
  });

  it("gives up shortly after the user closed the popup", async () => {
    const { fetch, calls } = fakeFetch([pending]);
    globalThis.fetch = fetch;
    const { waitForSession, SignInError } = loadFresh("common/signIn.js");
    const timing = fakeTiming();

    await assert.rejects(
      waitForSession("csrf", fakePopup(2), timing),
      (err) => err instanceof SignInError && err.reason === "cancelled",
    );
    // Two turns with the popup open, then the grace period.
    assert.equal(calls.length, 6);
    assert.equal(timing.now(), 5000);
  });

  it("reports at once a sign-in its page could not complete", async () => {
    for (const reason of ["expired", "failed"]) {
      const { fetch, calls } = fakeFetch([pending]);
      globalThis.fetch = fetch;
      const { waitForSession, SignInError } = loadFresh("common/signIn.js");
      const timing = fakeTiming();

      await assert.rejects(
        waitForSession("csrf", fakePopup(Infinity, [null, reason]), timing),
        (err) => err instanceof SignInError && err.reason === reason,
      );
      // On the turn the page said so: no grace period, this is no closed popup.
      assert.equal(calls.length, 2);
      assert.equal(timing.now(), 1000);
    }
  });

  it("takes the session over what the page says", async () => {
    const { fetch } = fakeFetch([authenticated]);
    globalThis.fetch = fetch;
    const { waitForSession } = loadFresh("common/signIn.js");
    const popup = fakePopup(Infinity, ["failed"]);

    const session = await waitForSession("csrf", popup, fakeTiming());

    assert.equal(session.access_token, "jwt");
    assert.equal(popup.checks, 0);
  });

  it("gives up after three minutes", async () => {
    const { fetch } = fakeFetch([pending]);
    globalThis.fetch = fetch;
    const { waitForSession, SignInError } = loadFresh("common/signIn.js");
    const timing = fakeTiming();

    await assert.rejects(
      waitForSession("csrf", fakePopup(), timing),
      (err) => err instanceof SignInError && err.reason === "timeout",
    );
    assert.equal(timing.now(), 180000);
  });

  it("survives a request lost to the network or to the server", async (t) => {
    t.mock.method(console, "warn", () => {});
    const { fetch, calls } = fakeFetch([
      pending,
      new TypeError("NetworkError when attempting to fetch resource."),
      [502, {}],
      authenticated,
    ]);
    globalThis.fetch = fetch;
    const { waitForSession } = loadFresh("common/signIn.js");

    const session = await waitForSession("csrf", fakePopup(), fakeTiming());

    assert.equal(session.access_token, "jwt");
    assert.equal(calls.length, 4);
  });

  it("stops at once when the backend no longer knows the session", async () => {
    for (const status of [400, 401, 403, 404]) {
      const { fetch, calls } = fakeFetch([pending, [status, {}], pending]);
      globalThis.fetch = fetch;
      const { waitForSession } = loadFresh("common/signIn.js");

      await assert.rejects(
        waitForSession("csrf", fakePopup(), fakeTiming()),
        new RegExp(`HTTP ${status}`),
      );
      assert.equal(calls.length, 2);
    }
  });
});

describe("transitWindow", () => {
  const TRANSIT_PAGE = `${BASE_URL}/addons/thunderbird/transit.html`;
  const loaded = { status: "complete", url: TRANSIT_PAGE };

  // A Thunderbird whose popup goes through the given states while loading.
  // `popup` is what it then answers about that window: its tabs, or an error
  // once the window is closed.
  function fakeBrowser({
    states = [loaded],
    injected = true,
    tabs,
    popup = [{ id: 3 }],
  } = {}) {
    const calls = {
      created: [],
      removed: [],
      injections: [],
      lookups: 0,
      windowLookups: [],
    };
    const queue = [...states];
    globalThis.browser = {
      windows: {
        create: async (options) => {
          calls.created.push(options);
          return { id: 7, tabs: tabs === undefined ? [{ id: 3 }] : tabs };
        },
        get: async (id, options) => {
          calls.windowLookups.push([id, options]);
          if (popup instanceof Error) throw popup;
          return { id, tabs: popup };
        },
        remove: async (id) => {
          calls.removed.push(id);
        },
      },
      tabs: {
        get: async (tabId) => {
          assert.equal(tabId, 3);
          calls.lookups += 1;
          return queue.length > 1 ? queue.shift() : queue[0];
        },
        query: async ({ windowId }) => {
          assert.equal(windowId, 7);
          return [{ id: 3 }];
        },
      },
      scripting: {
        executeScript: async (injection) => {
          calls.injections.push(injection);
          return [{ result: injected }];
        },
      },
    };
    return calls;
  }

  it("opens the popup on the transit page, without the token in its address", async () => {
    const calls = fakeBrowser();
    const { openTransitWindow } = loadFresh("common/transitWindow.js");

    await openTransitWindow("to/ken+1", fakeTiming());

    assert.equal(calls.created.length, 1);
    assert.equal(calls.created[0].url, TRANSIT_PAGE);
    assert.equal(calls.created[0].type, "popup");
    assert.equal(calls.created[0].linkHandler, "relaxed");
    assert.equal(calls.created[0].allowScriptsToClose, true);
    assert.ok(!JSON.stringify(calls.created).includes("ken"));
    assert.deepEqual(calls.removed, []);
  });

  it("hands the token to the page it opened, and nowhere else", async () => {
    const calls = fakeBrowser();
    const { openTransitWindow, startSignIn } = loadFresh(
      "common/transitWindow.js",
    );

    await openTransitWindow("to/ken+1", fakeTiming());

    assert.equal(calls.injections.length, 1);
    const [{ target, func, args }] = calls.injections;
    assert.deepEqual(target, { tabId: 3 });
    assert.equal(func, startSignIn);
    assert.deepEqual(args, [
      "thunderbird-transit",
      "transitToken",
      "to/ken+1",
      `${BASE_URL}/api/v1.0/authenticate/?returnTo=${encodeURIComponent(
        `${BASE_URL}/addons/thunderbird/success.html`,
      )}`,
    ]);
  });

  it("waits for the page to be there before handing the token over", async () => {
    const calls = fakeBrowser({
      states: [
        { status: "complete", url: undefined },
        { status: "loading", url: TRANSIT_PAGE },
        loaded,
      ],
    });
    const { openTransitWindow } = loadFresh("common/transitWindow.js");
    const timing = fakeTiming();

    await openTransitWindow("token", timing);

    assert.equal(calls.lookups, 3);
    assert.deepEqual(timing.sleeps, [100, 100]);
    assert.equal(calls.injections.length, 1);
  });

  it("finds the popup's tab where Thunderbird does not give it", async () => {
    const calls = fakeBrowser({ tabs: null });
    const { openTransitWindow } = loadFresh("common/transitWindow.js");

    await openTransitWindow("token", fakeTiming());

    assert.deepEqual(calls.injections[0].target, { tabId: 3 });
  });

  it("gives up and closes the popup when the page never loads", async () => {
    const calls = fakeBrowser({
      states: [{ status: "complete", url: "about:neterror?e=dnsNotFound" }],
    });
    const { openTransitWindow } = loadFresh("common/transitWindow.js");
    const timing = fakeTiming();

    await assert.rejects(openTransitWindow("token", timing), /did not load/);

    assert.equal(timing.now(), 20000);
    assert.equal(calls.injections.length, 0);
    assert.deepEqual(calls.removed, [7]);
  });

  it("never hands the token to a page on another address", async () => {
    for (const url of [
      `${TRANSIT_PAGE}#fragment`,
      `${BASE_URL}/addons/thunderbird/success.html`,
      "https://evil.example/addons/thunderbird/transit.html",
    ]) {
      const calls = fakeBrowser({ states: [{ status: "complete", url }] });
      const { openTransitWindow } = loadFresh("common/transitWindow.js");

      await assert.rejects(openTransitWindow("token", fakeTiming()));

      assert.equal(calls.injections.length, 0, url);
    }
  });

  it("stops when the deployment serves something else at that address", async () => {
    const calls = fakeBrowser({ injected: false });
    const { openTransitWindow } = loadFresh("common/transitWindow.js");

    await assert.rejects(
      openTransitWindow("token", fakeTiming()),
      /is not the add-on's sign-in page/,
    );
    assert.deepEqual(calls.removed, [7]);
  });

  it("tells whether the popup is still open", async () => {
    const calls = fakeBrowser();
    const { openTransitWindow } = loadFresh("common/transitWindow.js");
    const popup = await openTransitWindow("token", fakeTiming());

    assert.deepEqual(await popup.state(), { open: true, failure: null });
    // The tabs come with their address, for the pages the add-on may see.
    assert.deepEqual(calls.windowLookups, [[7, { populate: true }]]);

    fakeBrowser({ popup: new Error("Invalid window ID: 7") });
    assert.deepEqual(await popup.state(), { open: false, failure: null });
  });

  it("reads a failed sign-in in the address of the success page, and only there", async () => {
    const SUCCESS_PAGE = `${BASE_URL}/addons/thunderbird/success.html`;
    const cases = [
      [`${SUCCESS_PAGE}#expired`, "expired"],
      [`${SUCCESS_PAGE}#failed`, "failed"],
      [SUCCESS_PAGE, null],
      [`${SUCCESS_PAGE}#`, null],
      [`${SUCCESS_PAGE}#cancelled`, null],
      [`${SUCCESS_PAGE}#failed#expired`, null],
      [`${SUCCESS_PAGE}#failed?x`, null],
      [`${SUCCESS_PAGE}#constructor`, null],
      [`${SUCCESS_PAGE}?next=1#failed`, null],
      [`${TRANSIT_PAGE}#failed`, null],
      [`${BASE_URL}/#failed`, null],
      ["https://evil.example/addons/thunderbird/success.html#failed", null],
      // The identity provider's pages: Thunderbird does not give their address.
      [undefined, null],
    ];
    for (const [url, failure] of cases) {
      fakeBrowser();
      const { openTransitWindow } = loadFresh("common/transitWindow.js");
      const popup = await openTransitWindow("token", fakeTiming());

      fakeBrowser({ popup: [{ id: 3, url }] });
      assert.deepEqual(await popup.state(), { open: true, failure }, url);
    }
  });

  it("closes the popup whatever ends the sign-in", async () => {
    const calls = fakeBrowser();
    const { fetch } = fakeFetch([
      [201, { transit_token: "to/ken+1", csrf_token: "csrf" }],
      [404, {}],
    ]);
    globalThis.fetch = fetch;
    const { signIn } = loadFresh("common/signIn.js");

    await assert.rejects(signIn(fakeTiming()), /HTTP 404/);

    assert.equal(calls.injections.length, 1);
    assert.deepEqual(calls.removed, [7]);
  });
});
