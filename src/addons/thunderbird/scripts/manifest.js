// Turns the build settings (environment variables) into the parts of the
// extension that depend on the deployment it targets: manifest.json and the
// _locales catalogs Thunderbird reads the add-on's description from.
//
// An .xpi is built for one Meet deployment. Its origin ends up in
// host_permissions, never <all_urls>, so the installed add-on can only talk
// to that server.

const DEFAULT_BASE_URL = "https://meet.127.0.0.1.nip.io";
const DEFAULT_APP_NAME = "LaSuite Meet";
const DEFAULT_ADDON_ID = "meeting-link@meet.lasuite.numerique.gouv.fr";

const LOCAL_HOSTNAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);

// What Thunderbird takes as an add-on identifier: "name@domain", or a GUID
// between braces.
const ADDON_ID_PATTERN =
  /^(\{[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\}|[a-z0-9._-]*@[a-z0-9._-]+)$/i;
const ADDON_ID_MAX_LENGTH = 80;

function parseBaseUrl(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`THUNDERBIRD_BASE_URL is not a URL: ${value}`);
  }
  if (url.pathname !== "/" || url.search || url.hash) {
    throw new Error(
      `THUNDERBIRD_BASE_URL must be an origin, without a path: ${value}`,
    );
  }
  // The backend's add-on session cookie is Secure: plain HTTP only works on
  // the developer's own machine.
  const isLocal = LOCAL_HOSTNAMES.has(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && isLocal)) {
    throw new Error(`THUNDERBIRD_BASE_URL must use https: ${value}`);
  }
  return url;
}

// Thunderbird installs what this address tells it to, with full privileges:
// it has to be HTTPS.
function parseUpdateUrl(value) {
  if (!value) {
    return "";
  }
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`THUNDERBIRD_UPDATE_URL is not a URL: ${value}`);
  }
  if (url.protocol !== "https:") {
    throw new Error(`THUNDERBIRD_UPDATE_URL must use https: ${value}`);
  }
  return value;
}

function parseAddonId(value) {
  if (value.length > ADDON_ID_MAX_LENGTH || !ADDON_ID_PATTERN.test(value)) {
    throw new Error(
      `THUNDERBIRD_ADDON_ID must look like name@example.org: ${value}`,
    );
  }
  return value;
}

// The format chosen for this setting, the strict one of a manifest: one to
// four numbers of nine digits at most, without leading zeros. Thunderbird may
// tolerate more; a build does not. Thunderbird only updates to a version
// above the one installed.
const VERSION_PATTERN = /^(0|[1-9]\d{0,8})(\.(0|[1-9]\d{0,8})){0,3}$/;

function parseVersion(value) {
  // Not set: the version of package.json. Set to nothing is a mistake, a CI
  // step that gave no output for instance, and must not pass for that.
  if (value === undefined) {
    return "";
  }
  if (!VERSION_PATTERN.test(value)) {
    throw new Error(
      `THUNDERBIRD_ADDON_VERSION must be one to four numbers, like 1.2.3: "${value}"`,
    );
  }
  return value;
}

function readBuildConfig(env = process.env) {
  const baseUrl = parseBaseUrl(env.THUNDERBIRD_BASE_URL || DEFAULT_BASE_URL);
  return {
    baseUrl: baseUrl.origin,
    // Match patterns cannot hold a port.
    hostPermission: `${baseUrl.protocol}//${baseUrl.hostname}/*`,
    appName: env.THUNDERBIRD_APP_NAME || DEFAULT_APP_NAME,
    enableSourceTracking: env.THUNDERBIRD_ENABLE_SOURCE_TRACKING === "true",
    addonId: parseAddonId(env.THUNDERBIRD_ADDON_ID || DEFAULT_ADDON_ID),
    updateUrl: parseUpdateUrl(env.THUNDERBIRD_UPDATE_URL),
    version: parseVersion(env.THUNDERBIRD_ADDON_VERSION),
  };
}

function renderManifest(template, config, version) {
  const manifest = structuredClone(template);
  manifest.name = config.appName;
  manifest.version = config.version || version;
  manifest.host_permissions = [config.hostPermission];
  manifest.browser_specific_settings.gecko.id = config.addonId;
  if (config.updateUrl) {
    manifest.browser_specific_settings.gecko.update_url = config.updateUrl;
  }
  return manifest;
}

// The WebExtension catalog (_locales/<language>/messages.json) only carries
// what Thunderbird itself displays, in the Add-ons Manager. Every other
// string is read from the same translation.json through i18next.
function renderLocaleMessages(translation, config) {
  const description = translation.extension.description.replaceAll(
    "{{app_name}}",
    config.appName,
  );
  return {
    extensionDescription: {
      // A lone "$" starts a placeholder in this format.
      message: description.replaceAll("$", "$$$$"),
    },
  };
}

module.exports = {
  DEFAULT_ADDON_ID,
  DEFAULT_APP_NAME,
  DEFAULT_BASE_URL,
  readBuildConfig,
  renderLocaleMessages,
  renderManifest,
};
