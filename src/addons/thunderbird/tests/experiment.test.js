// Runs the privileged Experiment script outside of Thunderbird, against a
// DOM shaped like the calendar dialogs it targets and stand-ins for the few
// Thunderbird internals it calls. It checks the script's own logic; that the
// real dialogs still look like this is checked by running Thunderbird.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { afterEach, describe, it } = require("node:test");
const vm = require("node:vm");

const { JSDOM } = require("jsdom");

const { NOT_ROOMS, ROOMS } = require("./roomAddresses");

const SCRIPT = fs.readFileSync(
  path.resolve(
    __dirname,
    "../experiments/meeting-link/parent/ext-meeting-link.js",
  ),
  "utf8",
);

const ITEM_IFRAME_URL = "chrome://calendar/content/calendar-item-iframe.xhtml";
const BASE_URL = "https://meet.example.org";
const LINK = `${BASE_URL}/abc-defg-hij`;

const EDITOR_HTML = `<!doctype html><html><body><table id="event-grid">
  <tr id="event-grid-title-row"><th>Title</th><td><input id="item-title"></td></tr>
  <tr id="event-grid-location-row"><th>Location</th><td><input id="item-location"></td></tr>
  <tr id="event-grid-category-row"><th>Category</th><td></td></tr>
</table></body></html>`;

// What the background script sends for a deployment with telephony on.
const DETAILS = [
  "──────────",
  "Join the Meet meeting",
  "",
  LINK,
  "",
  "Or call in (audio only)",
  "(FR) +33 1 23 45 67 89",
  "Code 123 456 7890#",
  "──────────",
];
const DETAILS_HTML =
  "──────────<br>Join the Meet meeting<br><br>" +
  `<a href="${LINK}">${LINK}</a><br><br>` +
  "Or call in (audio only)<br>(FR) +33 1 23 45 67 89<br>" +
  "Code 123 456 7890#<br>──────────";

const SUMMARY_HTML = `<!doctype html><html><body><table>
  <tr class="location-row"><th>Location</th><td class="item-location"></td></tr>
</table></body></html>`;

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

// A request left unanswered keeps a five-minute timer running: shut every
// instance down so the test run can end.
const started = [];
afterEach(() => {
  for (const api of started.splice(0)) api.onShutdown(false);
});

// Loads the script the way Thunderbird does, in a scope providing its globals.
function loadExperiment() {
  const windowListeners = new Map();
  const notifications = [];

  class ExtensionAPIPersistent {
    constructor(extension) {
      this.extension = extension;
    }

    registerEventListener(options, params) {
      return this.PERSISTENT_EVENTS[options.event].call(this, options, params)
        .unregister;
    }

    primeListener(event, fire, params) {
      return this.PERSISTENT_EVENTS[event].call(this, { fire }, params);
    }
  }

  // What Thunderbird's EventManager does for a running background script.
  class EventManager {
    constructor({ context, event, extensionApi }) {
      Object.assign(this, { context, event, extensionApi });
    }

    api() {
      const unregister = new Map();
      return {
        addListener: (callback) => {
          const fire = {
            async: (...args) => Promise.resolve().then(() => callback(...args)),
          };
          unregister.set(
            callback,
            this.extensionApi.registerEventListener(
              { context: this.context, event: this.event, fire },
              [],
            ),
          );
        },
        removeListener: (callback) => {
          unregister.get(callback)?.();
          unregister.delete(callback);
        },
      };
    }
  }

  const sandbox = {
    console,
    ExtensionAPIPersistent,
    ExtensionCommon: { EventManager },
    ChromeUtils: {
      importESModule: () => ({
        ExtensionSupport: {
          registerWindowListener(id, listener) {
            windowListeners.set(id, listener);
            return true;
          },
          unregisterWindowListener(id) {
            windowListeners.delete(id);
          },
        },
      }),
    },
    Services: {
      io: {
        // nsIURI: prePath is all that comes before the path, user name and
        // password included; filePath has neither query nor fragment, which
        // pathQueryRef has.
        newURI(spec) {
          const url = new URL(spec);
          const credentials = url.password
            ? `${url.username}:${url.password}@`
            : url.username && `${url.username}@`;
          return {
            spec: url.href,
            prePath: `${url.protocol}//${credentials}${url.host}`,
            filePath: url.pathname,
            pathQueryRef: `${url.pathname}${url.search}${url.hash}`,
            schemeIs: (scheme) => url.protocol === `${scheme}:`,
          };
        },
      },
      obs: {
        notifyObservers: (subject, topic) => notifications.push(topic),
      },
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(SCRIPT, sandbox);

  const api = new sandbox.meetingLink({ id: "addon@example.org" });
  started.push(api);
  const background = api.getAPI({}).meetingLink;
  return { api, background, windowListeners, notifications };
}

// Thunderbird's description field: an <editor> element whose document is
// changed through its nsIHTMLEditor. This stand-in does what the real one was
// seen doing for the calls the script makes.
function addDescriptionEditor(doc, html = "") {
  // An empty description holds a placeholder line break.
  const { window } = new JSDOM(`<!doctype html><body>${html || "<br>"}</body>`);
  const body = window.document.body;
  const changed = () =>
    body.dispatchEvent(new window.Event("input", { bubbles: true }));
  // jsdom lays nothing out: only note what the view is asked to show.
  window.Element.prototype.scrollIntoView = function (options) {
    editor.calls.push(["scrollIntoView", this.localName, options.block]);
  };
  const editor = {
    rootElement: body,
    calls: [],
    get documentIsEmpty() {
      return body.innerHTML === "<br>";
    },
    beginningOfDocument() {
      editor.calls.push("beginningOfDocument");
    },
    insertElementAtSelection(element, deleteSelection) {
      editor.calls.push(["insertElementAtSelection", deleteSelection]);
      // The caret is at the start of an empty document, whose placeholder
      // the editor drops.
      body.replaceChildren(element);
      changed();
    },
    insertNode(node, parent, position, preserveSelection) {
      editor.calls.push(["insertNode", position, preserveSelection]);
      parent.insertBefore(node, parent.childNodes[position] ?? null);
      changed();
    },
  };

  const element = doc.createElement("editor");
  element.id = "item-description";
  element.contentWindow = window;
  element.contentDocument = window.document;
  element.getHTMLEditor = (contentWindow) => {
    assert.equal(contentWindow, window);
    return editor;
  };
  doc.body.append(element);

  return {
    element,
    editor,
    body,
    // What a user typing in the description amounts to.
    write(newHtml) {
      body.innerHTML = newHtml || "<br>";
      changed();
    },
  };
}

// The editor once Thunderbird has finished loading it. `description` is the
// HTML of the event's description, or null for a dialog without that field.
async function editorDocument(
  location = "",
  html = EDITOR_HTML,
  description = null,
) {
  const { window } = new JSDOM(html, { url: ITEM_IFRAME_URL });
  if (window.document.readyState !== "complete") {
    await new Promise((resolve) => window.addEventListener("load", resolve));
  }
  const input = window.document.getElementById("item-location");
  if (input) input.value = location;
  if (description !== null) {
    window.document.description = addDescriptionEditor(
      window.document,
      description,
    );
  }
  return window.document;
}

// A window hosting the editor in an <iframe>: the event dialog, or the main
// window when events are edited in a tab.
function hostWindow(frames = []) {
  const listeners = new Map();
  return {
    document: {
      querySelectorAll: () => frames.map((doc) => ({ contentDocument: doc })),
    },
    addEventListener: (type, listener) => listeners.set(type, listener),
    removeEventListener: (type) => listeners.delete(type),
    listeners,
  };
}

// What Thunderbird makes of a description that came as text alone: the same
// text as HTML, addresses turned into links.
function asHtml(text) {
  const escaped = text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
  return escaped
    .replaceAll(/https?:\/\/[^\s<>"]+/g, (url) => `<a href="${url}">${url}</a>`)
    .replaceAll("\n", "<br>");
}

// The read-only dialog of an event. `text` is its description, `html` the
// HTML form of it when the event came with one (calIItemBase.descriptionText
// and descriptionHTML).
function summaryWindow(location, text = null, html = null) {
  const dom = new JSDOM(SUMMARY_HTML, { runScripts: "outside-only" });
  const item = {
    getProperty: (name) => (name === "LOCATION" ? location : null),
    descriptionText: text,
    reads: 0,
    get descriptionHTML() {
      item.reads += 1;
      if (html !== null) return html;
      return text ? asHtml(text) : null;
    },
  };
  dom.window.arguments = [{ calendarEvent: item }];
  return dom.window;
}

// Starts the add-on with an editor already open, as when it gets enabled.
async function setup({
  location = "",
  description = "",
  configure = true,
} = {}) {
  const experiment = loadExperiment();
  const { api, background, windowListeners } = experiment;
  api.onStartup();
  if (configure) {
    await background.configure({
      baseUrl: BASE_URL,
      labels: {
        add: "Add a Meet link",
        adding: "Adding…",
        added: "Link added",
        join: "Join",
      },
    });
  }
  const doc = await editorDocument(location, EDITOR_HTML, description);
  windowListeners
    .get("addon@example.org:editor")
    .onLoadWindow(hostWindow([doc]));

  const row = doc.getElementById("lasuite-meet-link-row");
  return {
    ...experiment,
    doc,
    row,
    input: doc.getElementById("item-location"),
    description: doc.description,
    button: row?.querySelector("button"),
    status: row?.querySelector("[role=status]"),
  };
}

// Clicks "Add" and answers the way the background script does.
async function addLink(context, result) {
  const requests = [];
  context.background.onAddRequested.addListener((id) => requests.push(id));
  context.button.click();
  await tick();
  await context.background.applyResult(requests[0], result);
}

// Whether the button says it is unavailable, while staying focusable.
const busy = (button) => button.getAttribute("aria-disabled") === "true";

function type(input, value) {
  input.value = value;
  input.dispatchEvent(
    new input.ownerDocument.defaultView.Event("input", { bubbles: true }),
  );
}

describe("event editor", () => {
  it("adds its row right under the Location field", async () => {
    const { row, button } = await setup();

    assert.equal(row.localName, "tr");
    assert.equal(row.previousElementSibling.id, "event-grid-location-row");
    assert.deepEqual(
      [...row.children].map((cell) => cell.localName),
      ["th", "td"],
    );
    assert.equal(button.textContent, "Add a Meet link");
    assert.equal(button.disabled, false);
  });

  it("draws the application's mark before the label, for the eye only", async () => {
    const context = await setup();
    const { button } = context;

    const [icon, label] = button.children;
    assert.equal(icon.localName, "svg");
    assert.equal(icon.getAttribute("aria-hidden"), "true");
    assert.equal(icon.getAttribute("fill"), "currentColor");
    assert.equal(icon.querySelectorAll("path").length, 3);
    assert.equal(label.textContent, "Add a Meet link");

    // The label changes with the event, the icon stays.
    type(context.input, LINK);
    assert.equal(button.textContent, "Join");
    assert.equal(button.firstElementChild, icon);
  });

  it("waits for an editor that is still loading", async () => {
    const { api, windowListeners } = loadExperiment();
    api.onStartup();
    const host = hostWindow();
    windowListeners.get("addon@example.org:editor").onLoadWindow(host);

    const dom = new JSDOM(EDITOR_HTML, {
      url: ITEM_IFRAME_URL,
      runScripts: "outside-only",
      resources: "usable",
    });
    const doc = dom.window.document;
    // jsdom has finished loading by now: replay what Thunderbird does.
    Object.defineProperty(doc, "readyState", {
      configurable: true,
      get: () => "interactive",
    });
    host.listeners.get("DOMContentLoaded")({ target: doc });
    assert.equal(doc.getElementById("lasuite-meet-link-row"), null);

    delete doc.readyState;
    dom.window.dispatchEvent(new dom.window.Event("load"));
    assert.ok(doc.getElementById("lasuite-meet-link-row"));
  });

  it("ignores other documents loading in the same window", async () => {
    const { api, windowListeners } = loadExperiment();
    api.onStartup();
    const host = hostWindow();
    windowListeners.get("addon@example.org:editor").onLoadWindow(host);

    const other = new JSDOM(EDITOR_HTML, { url: "about:blank" }).window
      .document;
    host.listeners.get("DOMContentLoaded")({ target: other });
    assert.equal(other.getElementById("lasuite-meet-link-row"), null);
  });

  it("leaves a dialog it does not recognise alone", async () => {
    const { api, windowListeners } = loadExperiment();
    api.onStartup();
    const doc = await editorDocument(
      "",
      "<!doctype html><body><p>New dialog</p></body>",
    );
    windowListeners
      .get("addon@example.org:editor")
      .onLoadWindow(hostWindow([doc]));
    assert.equal(doc.getElementById("lasuite-meet-link-row"), null);
  });

  it("asks the background script for a link and writes it", async () => {
    const { background, input, button } = await setup();
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();

    assert.equal(requests.length, 1);
    assert.equal(button.textContent, "Adding…");
    assert.equal(busy(button), true);

    button.click();
    await tick();
    assert.equal(requests.length, 1, "a second click does not ask twice");

    await background.applyResult(requests[0], { ok: true, url: LINK });

    assert.equal(input.value, LINK);
    assert.equal(button.textContent, "Join");
    assert.equal(busy(button), false);
    assert.equal(button.disabled, false);
  });

  it("keeps the keyboard focus on the button while it works", async () => {
    const { background, doc, button } = await setup();
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));
    button.focus();

    button.click();
    await tick();

    // A disabled button cannot hold the focus: this one only says it is
    // unavailable.
    assert.equal(button.disabled, false);
    assert.equal(busy(button), true);
    assert.equal(doc.activeElement, button);

    await background.applyResult(requests[0], { ok: true, url: LINK });
    assert.equal(doc.activeElement, button);
  });

  it("says when the link is in, for as long as it is", async () => {
    const context = await setup();
    const { input, status, description } = context;
    assert.equal(status.getAttribute("role"), "status");

    await addLink(context, { ok: true, url: LINK, details: DETAILS });
    assert.equal(status.textContent, "Link added");

    // The user takes the meeting out of the event again.
    type(input, "");
    assert.equal(status.textContent, "Link added");
    description.write("");
    assert.equal(status.textContent, "");
  });

  it("tells Thunderbird the field changed", async () => {
    const { background, input, button } = await setup();
    const requests = [];
    let inputEvents = 0;
    background.onAddRequested.addListener((id) => requests.push(id));
    input.addEventListener("input", () => (inputEvents += 1));

    button.click();
    await tick();
    await background.applyResult(requests[0], { ok: true, url: LINK });

    assert.equal(inputEvents, 1);
  });

  it("keeps what the user already typed in the Location", async () => {
    const { background, input, button } = await setup({
      location: "Salle B12",
    });
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    await background.applyResult(requests[0], { ok: true, url: LINK });

    assert.equal(input.value, `Salle B12 ${LINK}`);
    assert.equal(button.textContent, "Join");
  });

  it("shows why it failed and lets the user try again", async () => {
    const { background, input, button, status } = await setup();
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    await background.applyResult(requests[0], {
      ok: false,
      error: "Sign-in was cancelled.",
    });

    assert.equal(input.value, "");
    assert.equal(status.textContent, "Sign-in was cancelled.");
    assert.equal(button.textContent, "Add a Meet link");
    assert.equal(busy(button), false);

    button.click();
    await tick();
    assert.equal(requests.length, 2);
    assert.equal(status.textContent, "");
  });

  it("drops the reason of a failure once the event has a link", async () => {
    const context = await setup();
    await addLink(context, { ok: false, error: "Sign-in was cancelled." });
    assert.equal(context.status.textContent, "Sign-in was cancelled.");

    type(context.input, LINK);

    assert.equal(context.button.textContent, "Join");
    assert.equal(context.status.textContent, "");
  });

  it("refuses to write a link to another site", async () => {
    const { background, input, button, status } = await setup();
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    await background.applyResult(requests[0], {
      ok: true,
      url: "https://evil.example/abc",
    });

    assert.equal(input.value, "");
    assert.equal(status.textContent, "An error occurred. Please try again.");
  });

  it("refuses to write another page of the deployment", async () => {
    for (const url of [
      `${BASE_URL}/test-connection`,
      `${BASE_URL}/api/v1.0/logout`,
      `${BASE_URL}//abc-defg-hij`,
      BASE_URL,
    ]) {
      const context = await setup({ description: "" });

      await addLink(context, { ok: true, url, details: [url] });

      assert.equal(context.input.value, "", url);
      assert.equal(context.description.body.innerHTML, "<br>", url);
      assert.equal(
        context.status.textContent,
        "An error occurred. Please try again.",
      );
    }
  });

  it("writes the link with the query and the fragment it comes with", async () => {
    const url = `${LINK}?from=thunderbird-addon#key`;
    const context = await setup();

    await addLink(context, { ok: true, url });

    assert.equal(context.input.value, url);
    assert.equal(context.button.textContent, "Join");
  });

  it("refuses a link wrapped in anything else", async () => {
    const context = await setup();

    await addLink(context, { ok: true, url: `Click ${LINK}` });

    assert.equal(context.input.value, "");
    assert.equal(
      context.status.textContent,
      "An error occurred. Please try again.",
    );
  });

  it("writes nothing when the user pasted a link in the Location meanwhile", async () => {
    const theirs = `${BASE_URL}/xyz-uvwx-rst`;
    const context = await setup({ description: "Agenda" });
    const { background, input, button, status, description } = context;
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    // The sign-in popup is open: the user gets on with the event.
    type(input, `Salle B12 ${theirs}`);
    assert.equal(button.textContent, "Adding…");
    await background.applyResult(requests[0], {
      ok: true,
      url: LINK,
      details: DETAILS,
    });

    assert.equal(input.value, `Salle B12 ${theirs}`);
    assert.equal(description.body.innerHTML, "Agenda");
    assert.deepEqual(description.editor.calls, []);
    assert.equal(button.textContent, "Join");
    assert.equal(busy(button), false);
    // Neither a confirmation, nothing was added, nor an error.
    assert.equal(status.textContent, "");
  });

  it("writes nothing when the user pasted a link in the description meanwhile", async () => {
    const theirs = `${BASE_URL}/xyz-uvwx-rst`;
    const context = await setup({ location: "Salle B12", description: "" });
    const { background, input, button, status, description } = context;
    const requests = [];
    const joined = [];
    background.onAddRequested.addListener((id) => requests.push(id));
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();
    description.write(`Agenda<br><a href="${theirs}">Our meeting</a>`);
    await background.applyResult(requests[0], {
      ok: true,
      url: LINK,
      details: DETAILS,
    });

    assert.equal(input.value, "Salle B12");
    assert.equal(
      description.body.innerHTML,
      `Agenda<br><a href="${theirs}">Our meeting</a>`,
    );
    assert.deepEqual(description.editor.calls, []);
    assert.equal(status.textContent, "");
    assert.equal(button.textContent, "Join");

    // One meeting in the event, and it is theirs.
    button.click();
    await tick();
    assert.deepEqual(joined, [theirs]);
    assert.equal(requests.length, 1);
  });

  it("reports no failure for an event that got its link meanwhile", async () => {
    const context = await setup();
    const { background, input, button, status } = context;
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    type(input, LINK);
    await background.applyResult(requests[0], {
      ok: false,
      error: "Sign-in was cancelled.",
    });

    assert.equal(input.value, LINK);
    assert.equal(status.textContent, "");
    assert.equal(button.textContent, "Join");
  });

  it("still writes next to what is not a meeting, typed meanwhile", async () => {
    const context = await setup();
    const { background, input, button } = context;
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    type(input, `Salle B12, ${BASE_URL}/test-connection`);
    await background.applyResult(requests[0], { ok: true, url: LINK });

    assert.equal(input.value, `Salle B12, ${BASE_URL}/test-connection ${LINK}`);
  });

  it("writes nothing to an event that stopped being editable meanwhile", async () => {
    const context = await setup({ description: "Agenda" });
    const { background, input, button, status, description } = context;
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    // Thunderbird locks the fields when the calendar becomes read-only.
    input.disabled = true;
    await tick();
    await background.applyResult(requests[0], {
      ok: true,
      url: LINK,
      details: DETAILS,
    });

    assert.equal(input.value, "");
    assert.equal(description.body.innerHTML, "Agenda");
    assert.deepEqual(description.editor.calls, []);
    assert.equal(button.textContent, "Add a Meet link");
    assert.equal(button.disabled, true);
    assert.equal(status.textContent, "An error occurred. Please try again.");
  });

  it("fails straight away when no background script listens", async () => {
    const { button, status } = await setup();

    button.click();
    await tick();

    assert.equal(busy(button), false);
    assert.equal(status.textContent, "An error occurred. Please try again.");
  });

  it("wakes a suspended background script up before firing", async () => {
    const { api, button, input } = await setup();
    const order = [];
    // What Thunderbird registers while the event page is suspended.
    const primed = api.primeListener("onAddRequested", {
      wakeup: async () => {
        order.push("wakeup");
        primed.convert({
          async: async (requestId) => {
            order.push("fired");
            api.settle(requestId, { ok: true, url: LINK });
          },
        });
      },
      async: async () => order.push("fired while suspended"),
    });

    button.click();
    await tick();
    await tick();

    assert.deepEqual(order, ["wakeup", "fired"]);
    assert.equal(input.value, LINK);
  });

  it("hands the event to no listener registered while it wakes one up", async () => {
    const { api, background, button } = await setup();
    const fired = [];
    const primed = api.primeListener("onAddRequested", {
      wakeup: async () => {
        // The background script starting: its listener takes the place of
        // the one Thunderbird kept for it, and must not come on top of it.
        background.onAddRequested.addListener(() => fired.push("late"));
        primed.convert({ async: async () => fired.push("woken") });
      },
      async: async () => fired.push("suspended"),
    });

    button.click();
    await tick();
    await tick();

    assert.deepEqual(fired, ["woken"]);
  });

  it("gives the control back when the background script cannot be started", async (t) => {
    const errors = t.mock.method(console, "error", () => {});
    const { api, button, status, input } = await setup();
    const fired = [];
    api.primeListener("onAddRequested", {
      wakeup: () => Promise.reject(new Error("Extension is shutting down")),
      async: async () => fired.push("fired"),
    });

    button.click();
    assert.equal(busy(button), true);
    await tick();
    await tick();

    assert.deepEqual(fired, []);
    assert.equal(busy(button), false);
    assert.equal(button.textContent, "Add a Meet link");
    assert.equal(status.textContent, "An error occurred. Please try again.");
    assert.equal(input.value, "");
    assert.equal(errors.mock.callCount(), 1);
  });

  it("gives the control back when the background script goes away", async (t) => {
    t.mock.method(console, "error", () => {});
    const { api, button, status, input } = await setup();
    // What Thunderbird answers when the script stops before it has replied.
    api.primeListener("onAddRequested", {
      async: () => Promise.reject(new Error("Message manager disconnected")),
    });

    button.click();
    assert.equal(busy(button), true);
    await tick();
    await tick();

    assert.equal(busy(button), false);
    assert.equal(button.textContent, "Add a Meet link");
    assert.equal(status.textContent, "An error occurred. Please try again.");
    assert.equal(input.value, "");
  });

  it("gives the control back when nothing ever answers", async (t) => {
    const experiment = loadExperiment();
    experiment.api.onStartup();
    experiment.api.configure({ baseUrl: BASE_URL });
    const doc = await editorDocument();
    // The control uses the timers of the window it lives in.
    t.mock.timers.enable({ apis: ["setTimeout"] });
    doc.defaultView.setTimeout = setTimeout;
    doc.defaultView.clearTimeout = clearTimeout;
    experiment.windowListeners
      .get("addon@example.org:editor")
      .onLoadWindow(hostWindow([doc]));
    const button = doc.querySelector("#lasuite-meet-link-row button");
    experiment.background.onAddRequested.addListener(() => {});

    button.click();
    assert.equal(busy(button), true);

    t.mock.timers.tick(5 * 60 * 1000);
    assert.equal(busy(button), false);
    assert.equal(
      doc.querySelector("#lasuite-meet-link-row [role=status]").textContent,
      "An error occurred. Please try again.",
    );
  });

  it("follows the Location as the user edits it", async () => {
    const { input, button } = await setup();
    const label = (value) => {
      type(input, value);
      return button.textContent;
    };

    assert.equal(label(LINK), "Join");
    assert.equal(label(""), "Add a Meet link");
    assert.equal(label(`Salle B12 ${LINK}`), "Join");
    assert.equal(label(`Rendez-vous sur ${LINK}.`), "Join");
    assert.equal(label(`Visio (${LINK})`), "Join");
    assert.equal(label(`<${LINK}>`), "Join");
    assert.equal(label(`« ${LINK} » ?`), "Join");
    assert.equal(label(`"${LINK}"!`), "Join");
    for (const notOurs of [
      "Salle B12",
      "https://meet.example.org.evil.example/abc",
      "https://meet.example.org@evil.example/abc",
      "https://evil.example/?next=https://meet.example.org/abc",
      "http://meet.example.org/abc",
      "https://meet.example.org:8443/abc",
      "javascript:alert(1)//https://meet.example.org/abc",
    ]) {
      assert.equal(label(notOurs), "Add a Meet link", notOurs);
    }
  });

  it("takes only the address of a room for a meeting", async () => {
    const { background, input, button } = await setup();
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    for (const [written] of ROOMS) {
      type(input, `Salle B12 (${written}).`);
      assert.equal(button.textContent, "Join", written);
      button.click();
      await tick();
      assert.equal(joined.pop(), written);
    }
    for (const address of NOT_ROOMS) {
      type(input, `Salle B12 (${address}).`);
      assert.equal(button.textContent, "Add a Meet link", address);
    }
    assert.deepEqual(joined, []);
  });

  it("lets a meeting be added next to another page of the deployment", async () => {
    const page = `${BASE_URL}/test-connection`;
    const context = await setup({ location: `Check your setup on ${page}` });
    assert.equal(context.button.textContent, "Add a Meet link");

    await addLink(context, { ok: true, url: LINK });

    assert.equal(context.input.value, `Check your setup on ${page} ${LINK}`);
    assert.equal(context.button.textContent, "Join");
  });

  it("joins the room, not the page of the deployment written before it", async () => {
    const { background, button } = await setup({
      location: `${BASE_URL}/test-connection then ${LINK}`,
      description: `<a href="${BASE_URL}/legal-terms">Terms</a>`,
    });
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("reads a long text in a time that follows its length", async () => {
    const { input, button, description } = await setup();
    // Punctuation that is not at the end of its word: what made the regular
    // expressions this used to rely on go over the same characters again and
    // again, for a minute with this much of it.
    const long = 300_000;
    const hostile = [
      `${"!".repeat(long)}x`,
      `${")".repeat(long)}x ${LINK}`,
      `https://${".".repeat(long)}x`,
      `${"(".repeat(long)}${LINK}${")".repeat(long)}`,
    ];

    const started = performance.now();
    type(input, hostile[0]);
    assert.equal(button.textContent, "Add a Meet link");
    type(input, hostile[1]);
    assert.equal(button.textContent, "Join");
    type(input, hostile[2]);
    assert.equal(button.textContent, "Add a Meet link");
    type(input, hostile[3]);
    assert.equal(button.textContent, "Join");
    type(input, "");
    description.write(`<p>${hostile[0]}</p><p>${hostile[2]}</p>`);
    assert.equal(button.textContent, "Add a Meet link");

    assert.ok(performance.now() - started < 3000);
  });

  it("opens the link through the background script on Join", async () => {
    const { background, button } = await setup({
      location: `Salle B12 ${LINK}`,
    });
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("opens the link without what is written around it", async () => {
    const { background, button } = await setup({
      location: `Salle B12 (<${LINK}>).`,
    });
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("cannot add a link to an event that cannot be edited", async () => {
    const { input, button } = await setup();

    input.disabled = true;
    await tick();
    assert.equal(button.disabled, true);

    input.disabled = false;
    await tick();
    assert.equal(button.disabled, false);
  });

  it("uses plain labels until the background script has configured it", async () => {
    const { background, button, input } = await setup({ configure: false });
    assert.equal(button.textContent, "Add a meeting link");

    type(input, LINK);
    assert.equal(button.textContent, "Add a meeting link");

    await background.configure({
      baseUrl: BASE_URL,
      labels: { add: "Ajouter un lien Visio", join: "Rejoindre" },
    });
    assert.equal(button.textContent, "Rejoindre");
    type(input, "");
    assert.equal(button.textContent, "Ajouter un lien Visio");
  });

  it("ignores an answer for a dialog that was closed meanwhile", async () => {
    const { api, background, doc, button } = await setup();
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    button.click();
    await tick();
    doc.defaultView.dispatchEvent(new doc.defaultView.Event("unload"));

    await background.applyResult(requests[0], { ok: true, url: LINK });
    assert.equal(api.controls.size, 0);
    assert.equal(api.pending.size, 0);
  });
});

describe("event description", () => {
  // The lines of the block the details were written in.
  const linesOf = (block) => {
    const lines = [""];
    for (const node of block.childNodes) {
      if (node.nodeName === "BR") lines.push("");
      else lines[lines.length - 1] += node.textContent;
    }
    return lines;
  };

  it("receives the meeting details along with the link", async () => {
    const context = await setup();
    const { body, editor } = context.description;

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.equal(context.input.value, LINK);
    assert.equal(body.innerHTML, `<div>${DETAILS_HTML}</div>`);
    assert.deepEqual(linesOf(body.firstChild), DETAILS);
    // Through the editor, which replaces the placeholder of an empty one.
    assert.deepEqual(editor.calls, [
      "beginningOfDocument",
      ["insertElementAtSelection", false],
    ]);
    assert.equal(context.button.textContent, "Join");
  });

  it("keeps what it already holds, the details coming last", async () => {
    const context = await setup({ description: "Agenda<br>Point 1" });
    const { body, editor } = context.description;

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.equal(
      body.innerHTML,
      `Agenda<br>Point 1<div><br>${DETAILS_HTML}</div>`,
    );
    // At the very end, without moving the caret but showing the block.
    assert.deepEqual(editor.calls, [
      ["insertNode", 3, true],
      ["scrollIntoView", "div", "nearest"],
    ]);
  });

  it("gets them after a list, not inside it", async () => {
    const context = await setup({
      description: "<p>Agenda</p><ul><li>budget</li><li>planning</li></ul>",
    });
    const { body } = context.description;

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.deepEqual(
      [...body.children].map((child) => child.localName),
      ["p", "ul", "div"],
    );
    assert.equal(body.querySelector("ul").children.length, 2);
  });

  it("only ever gets text, whatever is handed over", async () => {
    const context = await setup();
    const { body } = context.description;

    await addLink(context, {
      ok: true,
      url: LINK,
      details: [
        '<img src="x" onerror="alert(1)">',
        "<script>alert(1)</script>",
        " two\nlines\tand   spaces ",
        42,
        null,
        { toString: () => "<b>bold</b>" },
        "x".repeat(600),
      ],
    });

    assert.equal(body.querySelector("img, script, b"), null);
    assert.deepEqual(linesOf(body.firstChild), [
      '<img src="x" onerror="alert(1)">',
      "<script>alert(1)</script>",
      "two lines and spaces",
      "",
      "",
      "",
      "x".repeat(500),
    ]);
  });

  it("gets twenty lines at most", async () => {
    const context = await setup();

    await addLink(context, {
      ok: true,
      url: LINK,
      details: Array.from({ length: 30 }, (unused, index) => `Line ${index}`),
    });

    assert.equal(linesOf(context.description.body.firstChild).length, 20);
  });

  it("has no other link than the meeting's", async () => {
    const context = await setup();
    const { body } = context.description;

    await addLink(context, {
      ok: true,
      url: LINK,
      details: ["https://evil.example/abc", LINK, `${LINK}/elsewhere`],
    });

    assert.deepEqual(
      [...body.querySelectorAll("a")].map((link) => link.href),
      [LINK],
    );
  });

  it("stays as it was when no link is written", async () => {
    for (const result of [
      { ok: true, url: "https://evil.example/abc", details: DETAILS },
      { ok: false, error: "Sign-in was cancelled.", details: DETAILS },
    ]) {
      const context = await setup({ description: "Agenda" });

      await addLink(context, result);

      assert.equal(context.description.body.innerHTML, "Agenda");
      assert.deepEqual(context.description.editor.calls, []);
    }
  });

  it("is left alone when the answer carries no details", async () => {
    const context = await setup({ description: "Agenda" });

    await addLink(context, { ok: true, url: LINK });

    assert.equal(context.input.value, LINK);
    assert.equal(context.description.body.innerHTML, "Agenda");
  });

  it("is not needed for the link to reach the Location", async () => {
    const context = await setup({ description: null });
    assert.equal(context.button.textContent, "Add a Meet link");

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.equal(context.input.value, LINK);
    assert.equal(context.status.textContent, "Link added");
    assert.equal(context.button.textContent, "Join");
  });

  it("does not fail the request when its editor is not ready", async () => {
    const context = await setup();
    context.description.element.getHTMLEditor = () => {
      throw new Error("NS_ERROR_NOT_INITIALIZED");
    };

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.equal(context.input.value, LINK);
    assert.equal(context.status.textContent, "Link added");
    assert.equal(context.description.body.innerHTML, "<br>");
  });

  it("does not fail the request when its editor refuses the block", async (t) => {
    const errors = t.mock.method(console, "error", () => {});
    const context = await setup({ description: "Agenda" });
    context.description.editor.insertNode = () => {
      throw new Error("NS_ERROR_FAILURE");
    };

    await addLink(context, { ok: true, url: LINK, details: DETAILS });

    assert.equal(context.input.value, LINK);
    assert.equal(context.status.textContent, "Link added");
    assert.equal(context.button.textContent, "Join");
    assert.equal(errors.mock.callCount(), 1);
  });

  it("counts as a meeting when it holds the link", async () => {
    const { background, button } = await setup({
      location: "Salle B12",
      description: `Agenda<br>Rendez-vous sur ${LINK}`,
    });
    const requests = [];
    const joined = [];
    background.onAddRequested.addListener((id) => requests.push(id));
    background.onJoinRequested.addListener((url) => joined.push(url));

    assert.equal(button.textContent, "Join");
    button.click();
    await tick();

    assert.deepEqual(joined, [LINK]);
    assert.equal(requests.length, 0, "no second meeting for the event");
  });

  it("comes after the Location when both hold a link", async () => {
    const other = `${BASE_URL}/xyz-uvwx-rst`;
    const { background, button } = await setup({
      location: other,
      description: LINK,
    });
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();

    assert.deepEqual(joined, [other]);
  });

  it("is followed as the user edits it", async () => {
    const { button, description } = await setup();
    const label = (html) => {
      description.write(html);
      return button.textContent;
    };

    assert.equal(label(`See you on ${LINK}.`), "Join");
    assert.equal(label(""), "Add a Meet link");
    assert.equal(label(`<a href="${LINK}">click here</a>`), "Join");
    // Paragraphs are not glued into one word.
    assert.equal(label(`<p>Our meeting</p><p>${LINK}</p><p>Bye</p>`), "Join");
    for (const notOurs of [
      "Agenda<br>Point 1",
      "https://meet.example.org.evil.example/abc",
      "https://meet.example.org@evil.example/abc",
      "https://evil.example/?next=https://meet.example.org/abc",
      "http://meet.example.org/abc",
      '<a href="https://evil.example/abc">click here</a>',
      '<a href="javascript:alert(1)">click here</a>',
    ]) {
      assert.equal(label(notOurs), "Add a Meet link", notOurs);
    }
  });

  it("never opens where a link really leads when that is not ours", async () => {
    const { background, button } = await setup({
      description: `<a href="https://evil.example/abc">${LINK}</a>`,
    });
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    button.click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });
});

describe("summary dialog", () => {
  function open(location, description, html) {
    const experiment = loadExperiment();
    experiment.api.onStartup();
    experiment.api.configure({ baseUrl: BASE_URL, labels: { join: "Join" } });
    const window = summaryWindow(location, description, html);
    experiment.windowListeners
      .get("addon@example.org:summary")
      .onLoadWindow(window);
    return {
      ...experiment,
      row: window.document.getElementById("lasuite-meet-link-row"),
    };
  }

  it("offers to join an event that holds one of our links", async () => {
    const { background, row } = open(LINK);
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    assert.equal(row.hidden, false);
    assert.equal(row.previousElementSibling.className, "location-row");
    row.querySelector("button").click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("offers to join an event whose description holds the link", async () => {
    const { background, row } = open(
      "Salle B12",
      `Hello,\nLet us meet on ${LINK}\nBye`,
    );
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    assert.equal(row.hidden, false);
    row.querySelector("button").click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("offers to join when the link is only where a hyperlink leads", async () => {
    const { background, row } = open(
      "Salle B12",
      "Join the meeting",
      `<p>Hello,</p><p><a href="${LINK}">Join the meeting</a></p>`,
    );
    const joined = [];
    background.onJoinRequested.addListener((url) => joined.push(url));

    assert.equal(row.hidden, false);
    row.querySelector("button").click();
    await tick();

    assert.deepEqual(joined, [LINK]);
  });

  it("finds in a description what the editor finds in it", async () => {
    const descriptions = [
      // [text, HTML form or null, what the event's meeting is]
      [`See you on ${LINK}.`, null, LINK],
      ["Join the meeting", `<a href="${LINK}">Join the meeting</a>`, LINK],
      ["Our meeting", `<p>Our meeting</p><p>${LINK}</p><p>Bye</p>`, LINK],
      [`Join ${LINK}`, `<a href="https://evil.example/abc">${LINK}</a>`, LINK],
      // The HTML form is what both dialogs display.
      [`Join ${LINK}`, "<p>Join us</p>", null],
      ["Join", '<a href="https://evil.example/abc">Join</a>', null],
      ["Join", `<a href="${BASE_URL}/test-connection">Join</a>`, null],
      ["Join", '<a href="/abc-defg-hij">Join</a>', null],
      [
        "Join",
        `<base href="${BASE_URL}/"><a href="abc-defg-hij">Join</a>`,
        null,
      ],
      ["Agenda\nPoint 1", null, null],
    ];
    for (const [text, html, meeting] of descriptions) {
      const summary = open("", text, html);
      const editor = await setup({ description: html ?? asHtml(text) });
      const name = html ?? text;

      assert.equal(summary.row.hidden, meeting === null, name);
      assert.equal(
        editor.button.textContent,
        meeting === null ? "Add a Meet link" : "Join",
        name,
      );
      for (const { background, row, button } of [summary, editor]) {
        const joined = [];
        background.onJoinRequested.addListener((url) => joined.push(url));
        (button ?? row.querySelector("button")).click();
        await tick();
        assert.deepEqual(joined, meeting === null ? [] : [meeting], name);
      }
    }
  });

  it("shows nothing for a description Thunderbird does not display", () => {
    // An HTML form without the text that goes with it.
    for (const text of [null, "", "  \n "]) {
      const { row } = open("", text, `<a href="${LINK}">Join</a>`);
      assert.equal(row.hidden, true, JSON.stringify(text));
    }
  });

  it("only reads the HTML of an invitation, in a document of its own", async () => {
    const hostile =
      '<img src="https://evil.example/pixel.png" onerror="window.run = 1">' +
      "<script>window.run = 1</script>" +
      '<iframe src="https://evil.example/"></iframe>' +
      '<form action="https://evil.example/"><input name="q"></form>' +
      `<a href="${LINK}" onclick="window.run = 1">Join</a>`;
    const experiment = loadExperiment();
    experiment.api.onStartup();
    experiment.api.configure({ baseUrl: BASE_URL });
    const window = summaryWindow("", "Join", hostile);
    experiment.windowListeners
      .get("addon@example.org:summary")
      .onLoadWindow(window);
    await tick();

    const row = window.document.getElementById("lasuite-meet-link-row");
    assert.equal(row.hidden, false);
    assert.equal(row.querySelector("button").textContent, "Join");
    assert.equal(window.run, undefined);
    // Nothing of it reached the dialog: the row holds its two cells, the
    // button with its icon and label, and a status.
    assert.equal(
      window.document.querySelector("img, script, iframe, form, a"),
      null,
    );
    assert.deepEqual(
      Array.from(row.querySelectorAll("*"), (element) => element.localName),
      ["th", "td", "button", "svg", "path", "path", "path", "span", "span"],
    );
  });

  it("falls back to the text when the HTML cannot be read", async (t) => {
    const errors = t.mock.method(console, "error", () => {});
    const experiment = loadExperiment();
    experiment.api.onStartup();
    experiment.api.configure({ baseUrl: BASE_URL });
    const window = summaryWindow("", `Join ${LINK}`, "<p>Join</p>");
    window.DOMParser = class {
      parseFromString() {
        throw new Error("NS_ERROR_FAILURE");
      }
    };
    experiment.windowListeners
      .get("addon@example.org:summary")
      .onLoadWindow(window);

    // The dialog still gets its control, from the text of the event.
    const row = window.document.getElementById("lasuite-meet-link-row");
    assert.equal(row.hidden, false);
    assert.equal(row.querySelector("button").textContent, "Join");
    assert.equal(errors.mock.callCount(), 1);
    assert.match(String(errors.mock.calls[0].arguments[0]), /NS_ERROR_FAILURE/);
  });

  it("reads the description of an event once", async () => {
    const experiment = loadExperiment();
    experiment.api.onStartup();
    const window = summaryWindow("", `Join ${LINK}`);
    experiment.windowListeners
      .get("addon@example.org:summary")
      .onLoadWindow(window);
    const [{ calendarEvent }] = window.arguments;
    const row = window.document.getElementById("lasuite-meet-link-row");

    // Configured after the dialog opened, then clicked: one reading for all.
    await experiment.background.configure({ baseUrl: BASE_URL });
    row.querySelector("button").click();
    await tick();

    assert.equal(row.hidden, false);
    assert.equal(row.querySelector("button").textContent, "Join");
    assert.equal(calendarEvent.reads, 1);
  });

  it("shows nothing for any other event", () => {
    for (const location of [
      "",
      "Salle B12",
      "https://evil.example/abc",
      ...NOT_ROOMS,
    ]) {
      assert.equal(open(location).row.hidden, true, location);
    }
    for (const description of [
      "Agenda",
      "Join https://evil.example/abc",
      `Test your setup on ${BASE_URL}/test-connection first`,
    ]) {
      assert.equal(open("", description).row.hidden, true, description);
    }
  });

  it("never asks for a new link from a read-only view", async () => {
    const { api, background, row } = open("Salle B12");
    const requests = [];
    background.onAddRequested.addListener((id) => requests.push(id));

    row.querySelector("button").click();
    await tick();

    assert.equal(requests.length, 0);
    assert.equal(api.pending.size, 0);
  });
});

describe("shutdown", () => {
  it("removes everything it added when the add-on is disabled", async () => {
    const { api, doc, windowListeners, notifications } = await setup();
    // More than one dialog open: an editor in a second window, a summary.
    const second = await editorDocument(LINK);
    windowListeners
      .get("addon@example.org:editor")
      .onLoadWindow(hostWindow([second]));
    const summary = summaryWindow(LINK);
    windowListeners.get("addon@example.org:summary").onLoadWindow(summary);
    assert.equal(api.controls.size, 3);

    api.onShutdown(false);

    for (const document of [doc, second, summary.document]) {
      assert.equal(document.getElementById("lasuite-meet-link-row"), null);
    }
    assert.equal(api.controls.size, 0);
    assert.equal(windowListeners.size, 0);
    assert.deepEqual(notifications, ["startupcache-invalidate"]);
  });

  it("stops listening to the description", async () => {
    const { api, description } = await setup();
    const { contentDocument } = description.element;
    const removed = [];
    const removeEventListener = contentDocument.removeEventListener;
    contentDocument.removeEventListener = function (type, ...rest) {
      removed.push(type);
      return removeEventListener.call(this, type, ...rest);
    };

    api.onShutdown(false);

    assert.deepEqual(removed, ["input"]);
  });

  it("does nothing when Thunderbird itself is quitting", async () => {
    const { api, doc, notifications } = await setup();

    api.onShutdown(true);

    assert.ok(doc.getElementById("lasuite-meet-link-row"));
    assert.deepEqual(notifications, []);
  });
});
