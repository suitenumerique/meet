"use strict";

// Chrome-privileged half of the add-on. Thunderbird has no WebExtension API
// for the calendar event dialogs, so this Experiment adds one control next to
// the Location field:
//
// - "Add a meeting link" in the event editor (new and existing events, in a
//   window or in a tab), which asks the background script for a meeting, then
//   writes its link into the Location field and its details (link, phone
//   number and PIN code) at the end of the description;
// - "Join" wherever the Location or the description already holds a link of
//   this deployment, including the read-only summary dialog.
//
// It is deliberately small. It never makes a network request, never sees a
// token and never evaluates anything: signing in and creating the room happen
// in the sandboxed background script (src/background/background.js), reached
// only through configure() / applyResult() and the two events below. What
// that script hands over is only ever written as text.
//
// What it relies on inside Thunderbird (not a stable API, re-check it when a
// new major version ships):
//
// - the editor lives in calendar-item-iframe.xhtml, loaded in an <iframe> of
//   the event dialog window, or of the main window when
//   calendar.item.editInTab is set;
// - there, the Location field is <html:input id="item-location"> inside
//   <html:tr id="event-grid-location-row">, and Thunderbird saves whatever
//   the input holds, so writing its value is enough for new events too;
// - there too, the description is an HTML editor, <editor
//   id="item-description">, and Thunderbird only saves a description that
//   editor reports as modified, hence the changes made through its API;
// - the summary dialog renders the location in a ".location-row" table row
//   and receives the item as window.arguments[0].calendarEvent.
//
// Run against Thunderbird 140 ESR; the same markup is in the 153 ESR and
// 163 sources. If an element is missing, nothing is injected.

var { ExtensionSupport } = ChromeUtils.importESModule(
  "resource:///modules/ExtensionSupport.sys.mjs",
);

const XHTML_NS = "http://www.w3.org/1999/xhtml";

const EVENT_DIALOG_URL =
  "chrome://calendar/content/calendar-event-dialog.xhtml";
const MAIN_WINDOW_URL = "chrome://messenger/content/messenger.xhtml";
const SUMMARY_DIALOG_URL =
  "chrome://calendar/content/calendar-summary-dialog.xhtml";
const ITEM_IFRAME_URL = "chrome://calendar/content/calendar-item-iframe.xhtml";

const LOCATION_ROW_ID = "event-grid-location-row";
const LOCATION_INPUT_ID = "item-location";
const DESCRIPTION_EDITOR_ID = "item-description";
const SUMMARY_LOCATION_ROW_SELECTOR = ".location-row";

const ROW_ID = "lasuite-meet-link-row";

// Safety net: the background script answers every request, sign-in timeout
// included (3 minutes). If it never does, give the control back to the user.
const REQUEST_TIMEOUT_MS = 5 * 60 * 1000;
const MAX_LABEL_LENGTH = 150;
const MAX_DETAIL_LINES = 20;
const MAX_DETAIL_LENGTH = 500;

// NodeFilter.SHOW_TEXT: this scope has no NodeFilter of its own.
const SHOW_TEXT = 4;

const DEFAULT_LABELS = {
  add: "Add a meeting link",
  adding: "Adding…",
  added: "Meeting link inserted successfully",
  join: "Join",
  error: "An error occurred. Please try again.",
};

function cleanLabel(value) {
  if (typeof value !== "string") {
    return "";
  }
  return value.trim().slice(0, MAX_LABEL_LENGTH);
}

// Lines of plain text for a description, whatever was handed over.
function cleanLines(value) {
  if (!Array.isArray(value)) {
    return [];
  }
  return value
    .slice(0, MAX_DETAIL_LINES)
    .map((line) =>
      typeof line === "string"
        ? line.replace(/\s+/g, " ").trim().slice(0, MAX_DETAIL_LENGTH)
        : "",
    );
}

// "https://host[:port]" of an http(s) URL, null for anything else.
function originOf(url) {
  if (typeof url !== "string") {
    return null;
  }
  try {
    const uri = Services.io.newURI(url);
    return uri.schemeIs("https") || uri.schemeIs("http") ? uri.prePath : null;
  } catch {
    return null;
  }
}

// The HTML editor holding the description of the event being edited.
function descriptionEditor(doc) {
  try {
    const element = doc.getElementById(DESCRIPTION_EDITOR_ID);
    const editor = element?.getHTMLEditor(element.contentWindow);
    return editor?.rootElement ? editor : null;
  } catch {
    // Not there, or not ready to be edited.
    return null;
  }
}

// The links and the text of a description, one per line: all it takes to
// look for a meeting link in it.
function readDescription(editor) {
  const root = editor.rootElement;
  const parts = Array.from(
    root.querySelectorAll("a[href]"),
    (link) => link.href,
  );
  const walker = root.ownerDocument.createTreeWalker(root, SHOW_TEXT);
  while (walker.nextNode()) {
    parts.push(walker.currentNode.nodeValue);
  }
  return parts.join("\n");
}

// Adds lines of text at the end of a description, as one block. The line
// equal to `url` becomes a link.
function appendToDescription(editor, lines, url) {
  const root = editor.rootElement;
  const doc = root.ownerDocument;
  const empty = editor.documentIsEmpty;

  const block = doc.createElement("div");
  if (!empty) {
    // An empty line between what is already there and the block.
    block.append(doc.createElement("br"));
  }
  lines.forEach((line, index) => {
    if (index > 0) {
      block.append(doc.createElement("br"));
    }
    if (line === url) {
      const link = doc.createElement("a");
      link.href = url;
      link.textContent = url;
      block.append(link);
    } else if (line) {
      block.append(doc.createTextNode(line));
    }
  });

  // Both go through the editor: Thunderbird then knows the description has
  // to be saved, and Undo takes the whole block away.
  if (empty) {
    // An empty description holds a placeholder: let the editor replace it.
    // The caret ends up after the block, where the user can go on typing.
    editor.beginningOfDocument();
    editor.insertElementAtSelection(block, false);
  } else {
    // Last, whatever the description is made of, and without moving the
    // caret. The field is a few lines high: show where the details went.
    editor.insertNode(block, root, root.childNodes.length, true);
    block.scrollIntoView({ block: "nearest" });
  }
}

this.meetingLink = class extends ExtensionAPIPersistent {
  // Registered as persistent events so a click wakes the background script up
  // again after Thunderbird has suspended it (Manifest V3 event page).
  PERSISTENT_EVENTS = {
    onAddRequested({ fire }) {
      return this.trackListener("add", fire);
    },
    onJoinRequested({ fire }) {
      return this.trackListener("join", fire);
    },
  };

  constructor(...args) {
    super(...args);
    this.baseOrigin = null;
    this.labels = { ...DEFAULT_LABELS };
    this.listeners = { add: new Set(), join: new Set() };
    this.controls = new Set();
    this.pending = new Map();
    this.watchedWindows = new Map();
    this.windowListenerIds = [];
    this.requestCounter = 0;
  }

  // -- Extension lifecycle ---------------------------------------------------

  onStartup() {
    this.registerWindowListener(
      "editor",
      [EVENT_DIALOG_URL, MAIN_WINDOW_URL],
      (window) => this.watchEditorHost(window),
    );
    this.registerWindowListener("summary", [SUMMARY_DIALOG_URL], (window) =>
      this.injectSummary(window),
    );
  }

  onShutdown(isAppShutdown) {
    if (isAppShutdown) {
      return;
    }
    for (const id of this.windowListenerIds) {
      ExtensionSupport.unregisterWindowListener(id);
    }
    this.windowListenerIds = [];
    for (const stopWatching of this.watchedWindows.values()) {
      stopWatching();
    }
    this.watchedWindows.clear();
    for (const control of [...this.controls]) {
      control.dispose();
    }
    this.pending.clear();
    // Thunderbird caches Experiment scripts: without this, an updated add-on
    // would keep running the previous version of this file.
    Services.obs.notifyObservers(null, "startupcache-invalidate");
  }

  registerWindowListener(name, chromeURLs, onLoadWindow) {
    const id = `${this.extension.id}:${name}`;
    const registered = ExtensionSupport.registerWindowListener(id, {
      chromeURLs,
      onLoadWindow: (window) => {
        try {
          onLoadWindow(window);
        } catch (error) {
          console.error(error);
        }
      },
      onUnloadWindow: (window) => {
        this.watchedWindows.get(window)?.();
        this.watchedWindows.delete(window);
      },
    });
    if (registered) {
      this.windowListenerIds.push(id);
    }
  }

  // -- Injection -------------------------------------------------------------

  // The event dialog window and the main window (edit-in-tab) only host the
  // editor: wait for calendar-item-iframe.xhtml to load inside them.
  watchEditorHost(window) {
    if (this.watchedWindows.has(window)) {
      return;
    }

    const injectWhenLoaded = (doc) => {
      if (doc.readyState === "complete") {
        this.injectEditor(doc);
        return;
      }
      // Thunderbird fills the fields in its own "load" handler, registered
      // before this one, so the Location is known once this runs. It is also
      // early enough for the dialog to size itself around the extra row.
      doc.defaultView.addEventListener("load", () => this.injectEditor(doc), {
        once: true,
      });
    };

    const onContentLoaded = (event) => {
      let href = null;
      try {
        href = event.target?.location?.href;
      } catch {
        // Not a document this code may look at.
      }
      if (href === ITEM_IFRAME_URL) {
        injectWhenLoaded(event.target);
      }
    };

    window.addEventListener("DOMContentLoaded", onContentLoaded, true);
    this.watchedWindows.set(window, () =>
      window.removeEventListener("DOMContentLoaded", onContentLoaded, true),
    );

    // Editors opened before the add-on was installed or enabled.
    for (const frame of window.document.querySelectorAll("iframe")) {
      const doc = frame.contentDocument;
      if (doc?.location?.href === ITEM_IFRAME_URL) {
        injectWhenLoaded(doc);
      }
    }
  }

  injectEditor(doc) {
    const locationRow = doc.getElementById(LOCATION_ROW_ID);
    const locationInput = doc.getElementById(LOCATION_INPUT_ID);
    if (!locationRow || !locationInput || doc.getElementById(ROW_ID)) {
      return;
    }
    const window = doc.defaultView;
    const descriptionDocument =
      doc.getElementById(DESCRIPTION_EDITOR_ID)?.contentDocument ?? null;

    const control = this.createControl(doc, {
      getLocation: () => locationInput.value,
      setLocation: (value) => {
        locationInput.value = value;
        locationInput.dispatchEvent(
          new window.Event("input", { bubbles: true }),
        );
      },
      canEdit: () => !locationInput.disabled && !locationInput.readOnly,
      getDescription: () => {
        const editor = descriptionEditor(doc);
        return editor ? readDescription(editor) : "";
      },
      addToDescription: (lines, url) => {
        const editor = descriptionEditor(doc);
        if (editor) {
          appendToDescription(editor, lines, url);
        }
      },
    });

    // Follow what the user types and Thunderbird locking the fields of a
    // read-only calendar.
    const refresh = () => control.refresh();
    locationInput.addEventListener("input", refresh);
    locationInput.addEventListener("change", refresh);
    descriptionDocument?.addEventListener("input", refresh);
    const observer = new window.MutationObserver(refresh);
    observer.observe(locationInput, {
      attributes: true,
      attributeFilter: ["disabled", "readonly"],
    });
    control.onDispose(() => {
      locationInput.removeEventListener("input", refresh);
      locationInput.removeEventListener("change", refresh);
      descriptionDocument?.removeEventListener("input", refresh);
      observer.disconnect();
    });

    locationRow.after(control.row);
    control.refresh();
  }

  // Read-only view of an event (invitations, or an event opened without
  // editing it): only ever offers "Join".
  injectSummary(window) {
    const doc = window.document;
    const locationRow = doc.querySelector(SUMMARY_LOCATION_ROW_SELECTOR);
    const item = window.arguments?.[0]?.calendarEvent;
    if (!locationRow || !item || doc.getElementById(ROW_ID)) {
      return;
    }

    const control = this.createControl(doc, {
      getLocation: () => item.getProperty("LOCATION") || "",
      setLocation: null,
      canEdit: () => false,
      getDescription: () => item.descriptionText || "",
      addToDescription: null,
    });
    locationRow.after(control.row);
    control.refresh();
  }

  // Builds the table row holding the button, matching the two-column grid
  // both dialogs lay their fields out in.
  createControl(
    doc,
    { getLocation, setLocation, canEdit, getDescription, addToDescription },
  ) {
    const window = doc.defaultView;
    const row = doc.createElementNS(XHTML_NS, "tr");
    row.id = ROW_ID;
    const labelCell = doc.createElementNS(XHTML_NS, "th");
    const cell = doc.createElementNS(XHTML_NS, "td");
    const button = doc.createElementNS(XHTML_NS, "button");
    button.type = "button";
    button.className = "lasuite-meet-link-button";
    button.style.marginInline = "0";
    const status = doc.createElementNS(XHTML_NS, "span");
    status.className = "lasuite-meet-link-status";
    status.setAttribute("role", "status");
    status.style.marginInlineStart = "8px";
    cell.append(button, status);
    row.append(labelCell, cell);

    const disposers = [];
    const control = {
      row,
      window,
      requestId: null,
      timer: null,
      statusKind: null,
      disposed: false,

      // The link of this deployment the event already holds, if any. One in
      // the description counts too: adding another would leave the event with
      // two meetings.
      meetingUrl: () =>
        this.findMeetingUrl(getLocation()) ||
        this.findMeetingUrl(getDescription()),

      refresh: () => {
        if (control.disposed) {
          return;
        }
        const pending = Boolean(control.requestId);
        const hasMeeting = !pending && Boolean(control.meetingUrl());
        if (pending) {
          button.textContent = this.labels.adding;
          button.disabled = false;
        } else if (hasMeeting) {
          button.textContent = this.labels.join;
          button.disabled = false;
        } else {
          button.textContent = this.labels.add;
          button.disabled = !control.canEdit();
        }
        // While a request runs the button only says it is unavailable. A
        // disabled button would lose the focus, and the keyboard its place
        // in the dialog.
        if (pending) {
          button.setAttribute("aria-disabled", "true");
        } else {
          button.removeAttribute("aria-disabled");
        }
        button.style.opacity = pending ? "0.6" : "";
        // An error is about adding a link, a confirmation about the link that
        // was added: neither outlives that.
        if (
          (hasMeeting && control.statusKind === "error") ||
          (!hasMeeting && !pending && control.statusKind === "success")
        ) {
          control.setStatus("");
        }
        // Nothing to offer on an event that cannot be edited and has no link.
        row.hidden = !pending && !hasMeeting && !setLocation;
      },

      // Read out by screen readers when it changes, see role="status".
      setStatus: (message, kind = null) => {
        status.textContent = message;
        control.statusKind = message ? kind : null;
      },

      applyLink: (url) => {
        const current = getLocation().trim();
        // Keep what the user already typed there, a room name for instance.
        setLocation(current ? `${current} ${url}` : url);
      },

      applyDetails: (lines, url) => {
        if (!addToDescription || !lines.length) {
          return;
        }
        try {
          addToDescription(lines, url);
        } catch (error) {
          // The link is in the Location by now: not worth failing for.
          console.error(error);
        }
      },

      canEdit: () => Boolean(setLocation) && canEdit(),

      onDispose: (disposer) => disposers.push(disposer),

      dispose: () => {
        if (control.disposed) {
          return;
        }
        control.disposed = true;
        this.controls.delete(control);
        if (control.requestId) {
          this.pending.delete(control.requestId);
        }
        if (control.timer) {
          window.clearTimeout(control.timer);
        }
        for (const disposer of disposers) {
          try {
            disposer();
          } catch (error) {
            console.error(error);
          }
        }
        row.remove();
      },
    };

    button.addEventListener("click", () => this.onControlClicked(control));
    window.addEventListener("unload", () => control.dispose(), { once: true });
    this.controls.add(control);
    return control;
  }

  // -- Requests --------------------------------------------------------------

  onControlClicked(control) {
    if (control.disposed || control.requestId) {
      return;
    }
    const meetingUrl = control.meetingUrl();
    if (meetingUrl) {
      this.emit("join", [meetingUrl]);
      return;
    }
    if (!control.canEdit()) {
      control.refresh();
      return;
    }

    const requestId = `${Date.now()}-${++this.requestCounter}`;
    control.requestId = requestId;
    control.setStatus("");
    control.timer = control.window.setTimeout(
      () => this.settle(requestId, { ok: false }),
      REQUEST_TIMEOUT_MS,
    );
    this.pending.set(requestId, control);
    control.refresh();

    // Nobody listening, or a background script that stops before answering:
    // give the control back right away rather than at the timeout.
    const giveUp = () => this.settle(requestId, { ok: false });
    this.emit("add", [requestId], giveUp).then((delivered) => {
      if (!delivered) {
        giveUp();
      }
    });
  }

  settle(requestId, result) {
    const control = this.pending.get(requestId);
    if (!control) {
      return;
    }
    this.pending.delete(requestId);
    control.window.clearTimeout(control.timer);
    control.timer = null;
    control.requestId = null;
    if (control.disposed) {
      return;
    }

    // Only ever write a link of the deployment this add-on was built for.
    const url = result?.ok ? result.url : null;
    if (url && this.findMeetingUrl(url) === url && control.canEdit()) {
      control.applyLink(url);
      control.applyDetails(cleanLines(result.details), url);
      control.setStatus(this.labels.added, "success");
    } else {
      control.setStatus(
        cleanLabel(result?.error) || this.labels.error,
        "error",
      );
    }
    control.refresh();
  }

  // -- Events towards the background script ----------------------------------

  trackListener(kind, fire) {
    const listener = { fire };
    this.listeners[kind].add(listener);
    return {
      unregister: () => {
        this.listeners[kind].delete(listener);
      },
      convert(newFire) {
        listener.fire = newFire;
      },
    };
  }

  // Resolves with whether the event reached a listener. `onLost` is called
  // if that listener then goes away without having handled it.
  async emit(kind, args, onLost) {
    let delivered = false;
    for (const listener of [...this.listeners[kind]]) {
      try {
        // A suspended background script has to be started first; waking it
        // swaps listener.fire for the real one (see convert() above).
        if (listener.fire.wakeup) {
          await listener.fire.wakeup();
        }
        listener.fire.async(...args).catch((error) => {
          console.error(error);
          onLost?.();
        });
        delivered = true;
      } catch (error) {
        console.error(error);
      }
    }
    return delivered;
  }

  // -- Helpers ---------------------------------------------------------------

  // First URL in a text that points at this deployment, or null.
  findMeetingUrl(text) {
    if (!this.baseOrigin || typeof text !== "string") {
      return null;
    }
    for (const word of text.split(/\s+/)) {
      // "(https://…)", "<https://…>." and the like.
      const candidate = word
        .replace(/^[(<["'«]+/, "")
        .replace(/[)\]>"'».,;:!?]+$/, "");
      if (!/^https?:\/\//i.test(candidate)) {
        continue;
      }
      if (originOf(candidate) === this.baseOrigin) {
        return candidate;
      }
    }
    return null;
  }

  configure(options) {
    const origin = originOf(options?.baseUrl);
    if (origin) {
      this.baseOrigin = origin;
    }
    for (const key of Object.keys(DEFAULT_LABELS)) {
      const label = cleanLabel(options?.labels?.[key]);
      if (label) {
        this.labels[key] = label;
      }
    }
    for (const control of this.controls) {
      control.refresh();
    }
  }

  getAPI(context) {
    return {
      meetingLink: {
        configure: async (options) => this.configure(options),
        applyResult: async (requestId, result) =>
          this.settle(requestId, result),
        onAddRequested: new ExtensionCommon.EventManager({
          context,
          module: "meetingLink",
          event: "onAddRequested",
          extensionApi: this,
        }).api(),
        onJoinRequested: new ExtensionCommon.EventManager({
          context,
          module: "meetingLink",
          event: "onJoinRequested",
          extensionApi: this,
        }).api(),
      },
    };
  }
};
