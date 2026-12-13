// Where the settings come from depends on who is asking:
//
// - background.js ships inside the installed .xpi. It cannot ask a server
//   which server to talk to, so its values are baked in at build time by
//   webpack's DefinePlugin, from THUNDERBIRD_BASE_URL and friends.
// - transit.html / success.html are served by the Meet deployment itself:
//   they talk to the origin they come from, and read the name to display
//   from `window.__APP_CONFIG__`, a config.js Helm writes per deployment.
//   One built image therefore serves any number of environments.
const runtimeConfig =
  (typeof window !== "undefined" && window.__APP_CONFIG__) || {};

const ownOrigin =
  typeof window !== "undefined" && /^https?:$/.test(window.location?.protocol)
    ? window.location.origin
    : "";

// A loop rather than /\/+$/: such an expression can take a time that grows
// with the square of the length of what it reads, and the code analysis
// reports every one of them. This value is a build setting, not hostile.
function withoutTrailingSlashes(value) {
  let end = value.length;
  while (end > 0 && value[end - 1] === "/") {
    end -= 1;
  }
  return value.slice(0, end);
}

const BASE_URL = withoutTrailingSlashes(
  process.env.THUNDERBIRD_BASE_URL || ownOrigin,
);

const APP_NAME =
  runtimeConfig.APP_NAME || process.env.THUNDERBIRD_APP_NAME || "LaSuite Meet";

const ENABLE_SOURCE_TRACKING =
  process.env.THUNDERBIRD_ENABLE_SOURCE_TRACKING === "true";

module.exports = {
  BASE_URL,
  APP_NAME,
  ENABLE_SOURCE_TRACKING,
};
