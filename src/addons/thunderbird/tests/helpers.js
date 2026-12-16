const path = require("node:path");

const SRC = path.resolve(__dirname, "../src");
const BASE_URL = "https://meet.example.org";

// The modules under src/ read their settings when they are first required
// (webpack bakes them in for the real build). Tests need them fresh, with
// their own settings.
function loadFresh(modulePath, env = {}) {
  for (const key of Object.keys(require.cache)) {
    if (key.startsWith(SRC)) delete require.cache[key];
  }
  for (const key of Object.keys(process.env)) {
    if (key.startsWith("THUNDERBIRD_")) delete process.env[key];
  }
  Object.assign(process.env, { THUNDERBIRD_BASE_URL: BASE_URL, ...env });
  return require(path.join(SRC, modulePath));
}

// In-memory stand-in for browser.storage.local.
function fakeStorage(initial = {}) {
  const data = { ...initial };
  return {
    data,
    async get(key) {
      return key in data ? { [key]: data[key] } : {};
    },
    async set(items) {
      Object.assign(data, items);
    },
    async remove(key) {
      delete data[key];
    },
  };
}

// Answers fetch() from a queue of [status, body] pairs and records the calls.
function fakeFetch(responses) {
  const queue = [...responses];
  const calls = [];
  const fetch = async (url, options = {}) => {
    calls.push({ url, options });
    const next = queue.length > 1 ? queue.shift() : queue[0];
    if (next instanceof Error) throw next;
    const [status, body] = next;
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => body,
    };
  };
  return { fetch, calls };
}

// A clock that only moves when the code under test sleeps.
function fakeTiming() {
  let now = 0;
  const sleeps = [];
  return {
    sleeps,
    now: () => now,
    sleep: async (ms) => {
      sleeps.push(ms);
      now += ms;
    },
  };
}

module.exports = { BASE_URL, fakeFetch, fakeStorage, fakeTiming, loadFresh };
