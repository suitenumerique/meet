"use strict";

// Chrome-privileged half of the add-on. Thunderbird has no WebExtension API
// for the calendar event dialogs, so this Experiment adds one control next to
// the Location field:
//
// - "Add a meeting link" in the event editor (new and existing events, in a
//   window or in a tab), which asks the background script for a meeting, then
//   writes its link into the Location field and its details (link, phone
//   number and PIN code) at the end of the description;
// - "Join" wherever the Location or the description already holds the address
//   of a room of this deployment, including the read-only summary dialog.
//
// It is deliberately small. It never makes a network request, never sees a
// token and never evaluates anything: signing in and creating the room happen
// in the sandboxed background script (src/background/background.js), reached
// only through configure() / applyResult() and the two events below. What
// that script hands over is only ever written as text.
//
// What it reads is not to be trusted either: the Location and the description
// of an invitation are written by whoever sent it. They are only ever looked
// through for the address of a room, in time proportional to their length.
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
//   and receives the item as window.arguments[0].calendarEvent, whose
//   descriptionText and descriptionHTML are what Thunderbird displays.
//
// Run against Thunderbird 140 ESR; the same markup is in the 153 ESR and
// 163 sources. If an element is missing, nothing is injected.

const { ExtensionSupport } = ChromeUtils.importESModule(
  "resource:///modules/ExtensionSupport.sys.mjs",
);

const XHTML_NS = "http://www.w3.org/1999/xhtml";
const SVG_NS = "http://www.w3.org/2000/svg";

// The mark of the application, as drawn in its logo
// (docker/dinum-frontend/logo.svg), without the name next to it. It
// takes the colour of the button's text, in light and dark themes alike.
const ICON_VIEW_BOX = "5 31 150 111";
const ICON_PATHS = [
  "M5.61135 65.6951C5 68.832 5 72.6949 5 79.1656V94.7307C5 102.759 5 106.773 6.16756 110.366C7.20062 113.546 8.89041 116.472 11.1274 118.957C13.6555 121.765 17.1318 123.772 24.0842 127.786L37.564 135.568C43.7169 139.121 47.1472 141.101 50.4165 142.054V94.0288C50.4165 91.6281 49.1052 89.4192 46.9976 88.2696L5.61135 65.6951Z",
  "M118.313 72.7489V97.7898C118.313 101.252 119.818 104.544 122.436 106.809L140.459 122.406C141.513 123.298 142.608 124.028 143.744 124.596C144.92 125.123 146.056 125.387 147.151 125.387C149.503 125.387 151.389 124.616 152.809 123.075C154.269 121.493 154.999 119.445 154.999 116.93V53.6577C154.999 51.1431 154.269 49.1151 152.809 47.5738C151.389 45.992 149.503 45.2011 147.151 45.2011C146.056 45.2011 144.92 45.4647 143.744 45.992C142.608 46.5193 141.513 47.2494 140.459 48.1822L122.45 63.7172C119.823 65.983 118.313 69.28 118.313 72.7489Z",
  "M11.6345 56.7522C11.1333 56.4788 10.6078 56.2937 10.0757 56.1915C10.4114 55.7628 10.7622 55.3452 11.1276 54.9394C13.6558 52.1315 17.132 50.1245 24.0845 46.1105L37.5643 38.3279C44.5167 34.3139 47.993 32.3069 51.6887 31.5213C54.9587 30.8262 58.3383 30.8262 61.6083 31.5213C65.304 32.3069 68.7803 34.3139 75.7327 38.3279L89.0535 46.0187C89.1066 46.0492 89.1597 46.0798 89.2129 46.1105C96.1653 50.1245 99.6416 52.1316 102.17 54.9394C104.407 57.4238 106.096 60.3506 107.13 63.5301C108.297 67.1235 108.297 71.1375 108.297 79.1656V94.7307C108.297 102.759 108.297 106.773 107.13 110.366C106.096 113.546 104.407 116.473 102.17 118.957C99.6416 121.765 96.1655 123.772 89.2133 127.785C89.1537 127.82 89.0936 127.855 89.0341 127.889L75.7327 135.568C68.7803 139.582 65.304 141.589 61.6083 142.375C61.4564 142.407 61.3043 142.438 61.1519 142.467L61.1519 94.0288C61.1519 87.6997 57.6948 81.8761 52.1386 78.8455L11.6345 56.7522Z",
];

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

// The path of a room, as the web application writes it and accepts it back:
// see roomIdPattern and extractRoomId() in
// src/frontend/src/features/rooms/utils/isRoomValid.ts. Any other page of
// the deployment is not a meeting, and "Join" must not open it.
const ROOM_PATH = /^\/[a-z]{3}-[a-z]{4}-[a-z]{3}\/?$/;

// What a sentence puts around an address: "(https://…)", "<https://…>." and
// the like.
const OPENING_PUNCTUATION = new Set(["(", "<", "[", '"', "'", "«"]);
const CLOSING_PUNCTUATION = new Set([
  ")",
  "]",
  ">",
  '"',
  "'",
  "»",
  ".",
  ",",
  ";",
  ":",
  "!",
  "?",
]);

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

// A word without the punctuation around it. Two plain loops rather than a
// regular expression, which can take a time that grows with the square of
// the word's length: the words come from invitations.
function unwrap(word) {
  let start = 0;
  let end = word.length;
  while (start < end && OPENING_PUNCTUATION.has(word[start])) {
    start += 1;
  }
  while (end > start && CLOSING_PUNCTUATION.has(word[end - 1])) {
    end -= 1;
  }
  return word.slice(start, end);
}

// The parsed form of an http(s) address, null for anything else.
function webUri(url) {
  if (typeof url !== "string") {
    return null;
  }
  try {
    const uri = Services.io.newURI(url);
    return uri.schemeIs("https") || uri.schemeIs("http") ? uri : null;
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

// The links and the text under an element, one per line: all it takes to
// look for a meeting link there.
function linksAndText(root) {
  const parts = Array.from(root.querySelectorAll("a[href]"), (link) =>
    link.getAttribute("href"),
  );
  const walker = root.ownerDocument.createTreeWalker(root, SHOW_TEXT);
  while (walker.nextNode()) {
    parts.push(walker.currentNode.nodeValue);
  }
  return parts.join("\n");
}

// The description of an event that is only displayed, read the way
// Thunderbird displays it: nothing for an event without a text, its HTML form
// otherwise. That is also what the editor would hold, so that both dialogs
// find the same links, one only written in an href included.
//
// The HTML is the sender's. It is parsed into a document of its own, where
// nothing runs and nothing is loaded, and only read.
function readItemDescription(item, window) {
  const text = item.descriptionText;
  if (typeof text !== "string" || !text.trim()) {
    return "";
  }
  try {
    const html = item.descriptionHTML;
    if (typeof html === "string" && html) {
      const parsed = new window.DOMParser().parseFromString(html, "text/html");
      return linksAndText(parsed.body);
    }
  } catch (error) {
    console.error(error);
  }
  return text;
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

// Thunderbird looks the class up on the global of this script, by the name
// the manifest gives the API.
globalThis.meetingLink = class extends ExtensionAPIPersistent {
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
    // dispose() takes the control out of the set, which a Set allows while it
    // is being gone through.
    for (const control of this.controls) {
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
        return editor ? linksAndText(editor.rootElement) : "";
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

    // The event does not change while this dialog shows it: read once.
    let description = null;
    const control = this.createControl(doc, {
      getLocation: () => item.getProperty("LOCATION") || "",
      setLocation: null,
      canEdit: () => false,
      getDescription: () => {
        description ??= readItemDescription(item, window);
        return description;
      },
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
    button.style.display = "inline-flex";
    button.style.alignItems = "center";
    button.style.gap = "6px";
    // Decoration only: the label next to it says what the button does.
    const icon = doc.createElementNS(SVG_NS, "svg");
    icon.setAttribute("viewBox", ICON_VIEW_BOX);
    icon.setAttribute("width", "19");
    icon.setAttribute("height", "14");
    icon.setAttribute("fill", "currentColor");
    icon.setAttribute("aria-hidden", "true");
    for (const shape of ICON_PATHS) {
      const path = doc.createElementNS(SVG_NS, "path");
      path.setAttribute("d", shape);
      icon.append(path);
    }
    const label = doc.createElementNS(XHTML_NS, "span");
    button.append(icon, label);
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
      // "error", "success", or "" while the status says nothing.
      statusKind: "",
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
          label.textContent = this.labels.adding;
          button.disabled = false;
        } else if (hasMeeting) {
          label.textContent = this.labels.join;
          button.disabled = false;
        } else {
          label.textContent = this.labels.add;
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
      setStatus: (message, kind = "") => {
        status.textContent = message;
        control.statusKind = message ? kind : "";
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
      this.emit("join", [meetingUrl]).catch((error) => console.error(error));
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
    this.emit("add", [requestId], giveUp)
      .then((delivered) => {
        if (!delivered) {
          giveUp();
        }
      })
      .catch((error) => {
        console.error(error);
        giveUp();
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

    const url = result?.ok ? result.url : null;
    if (control.meetingUrl()) {
      // The user gave the event a meeting while this one was on its way, by
      // pasting a link into the Location or the description. Writing a second
      // one would send attendees to two rooms: leave the event as it is.
      control.setStatus("");
    } else if (url && this.findMeetingUrl(url) === url && control.canEdit()) {
      // Only ever the address of a room of the deployment this add-on was
      // built for, and nothing around it.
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
    // The listeners there are now: starting the background script must not
    // hand this event to one it registers meanwhile.
    const listeners = Array.from(this.listeners[kind]);
    const delivered = await Promise.all(
      listeners.map((listener) => this.deliver(listener, args, onLost)),
    );
    return delivered.includes(true);
  }

  async deliver(listener, args, onLost) {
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
      return true;
    } catch (error) {
      console.error(error);
      return false;
    }
  }

  // -- Helpers ---------------------------------------------------------------

  // Whether an address is that of a room of this deployment: its origin, then
  // the path the web application gives a room. A query and a fragment may
  // follow, an encryption key for instance.
  isRoomUrl(url) {
    const uri = webUri(url);
    return (
      uri !== null &&
      uri.prePath === this.baseOrigin &&
      ROOM_PATH.test(uri.filePath)
    );
  }

  // First address of a room of this deployment in a text, or null.
  findMeetingUrl(text) {
    if (!this.baseOrigin || typeof text !== "string") {
      return null;
    }
    for (const word of text.split(/\s+/)) {
      const candidate = unwrap(word);
      if (/^https?:\/\//i.test(candidate) && this.isRoomUrl(candidate)) {
        return candidate;
      }
    }
    return null;
  }

  configure(options) {
    const origin = webUri(options?.baseUrl)?.prePath;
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
