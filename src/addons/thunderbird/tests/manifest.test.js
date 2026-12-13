const assert = require("node:assert/strict");
const { describe, it } = require("node:test");

const template = require("../manifest.template.json");
const {
  DEFAULT_ADDON_ID,
  readBuildConfig,
  renderLocaleMessages,
  renderManifest,
} = require("../scripts/manifest");

describe("readBuildConfig", () => {
  it("targets the local development stack by default", () => {
    assert.deepEqual(readBuildConfig({}), {
      baseUrl: "https://meet.127.0.0.1.nip.io",
      hostPermission: "https://meet.127.0.0.1.nip.io/*",
      appName: "LaSuite Meet",
      enableSourceTracking: false,
      addonId: DEFAULT_ADDON_ID,
      updateUrl: "",
    });
  });

  it("reads every setting from the environment", () => {
    const config = readBuildConfig({
      THUNDERBIRD_BASE_URL: "https://visio.example.org/",
      THUNDERBIRD_APP_NAME: "Visio",
      THUNDERBIRD_ENABLE_SOURCE_TRACKING: "true",
      THUNDERBIRD_ADDON_ID: "visio@example.org",
      THUNDERBIRD_UPDATE_URL: "https://example.org/updates.json",
    });
    assert.deepEqual(config, {
      baseUrl: "https://visio.example.org",
      hostPermission: "https://visio.example.org/*",
      appName: "Visio",
      enableSourceTracking: true,
      addonId: "visio@example.org",
      updateUrl: "https://example.org/updates.json",
    });
  });

  it("leaves the port out of the host permission", () => {
    const config = readBuildConfig({
      THUNDERBIRD_BASE_URL: "https://meet.example.org:8443",
    });
    assert.equal(config.baseUrl, "https://meet.example.org:8443");
    assert.equal(config.hostPermission, "https://meet.example.org/*");
  });

  it("accepts plain HTTP on the developer's machine only", () => {
    assert.equal(
      readBuildConfig({ THUNDERBIRD_BASE_URL: "http://localhost:8071" })
        .hostPermission,
      "http://localhost/*",
    );
    assert.throws(
      () =>
        readBuildConfig({ THUNDERBIRD_BASE_URL: "http://meet.example.org" }),
      /must use https/,
    );
  });

  it("refuses anything but an origin", () => {
    for (const value of [
      "meet.example.org",
      "https://meet.example.org/meet",
      "https://meet.example.org/?a=1",
      "ftp://meet.example.org",
    ]) {
      assert.throws(
        () => readBuildConfig({ THUNDERBIRD_BASE_URL: value }),
        /THUNDERBIRD_BASE_URL/,
        value,
      );
    }
  });

  it("refuses an update URL that is not HTTPS", () => {
    for (const value of ["http://example.org/updates.json", "updates.json"]) {
      assert.throws(
        () => readBuildConfig({ THUNDERBIRD_UPDATE_URL: value }),
        /THUNDERBIRD_UPDATE_URL/,
        value,
      );
    }
  });

  it("refuses an identifier Thunderbird would not install", () => {
    for (const value of [
      "visio",
      "visio add-on@example.org",
      "{not-a-guid}",
      `${"a".repeat(80)}@example.org`,
    ]) {
      assert.throws(
        () => readBuildConfig({ THUNDERBIRD_ADDON_ID: value }),
        /THUNDERBIRD_ADDON_ID/,
        value,
      );
    }
    for (const value of [
      "visio@example.org",
      "@visio",
      "{a025f0f6-757a-4790-97f3-99c66c4a5795}",
    ]) {
      assert.equal(
        readBuildConfig({ THUNDERBIRD_ADDON_ID: value }).addonId,
        value,
      );
    }
  });
});

describe("renderManifest", () => {
  const config = readBuildConfig({
    THUNDERBIRD_BASE_URL: "https://visio.example.org",
    THUNDERBIRD_APP_NAME: "Visio",
  });

  it("fills in what depends on the deployment", () => {
    const manifest = renderManifest(template, config, "1.2.3");
    assert.equal(manifest.name, "Visio");
    assert.equal(manifest.version, "1.2.3");
    assert.deepEqual(manifest.host_permissions, [
      "https://visio.example.org/*",
    ]);
    assert.deepEqual(manifest.browser_specific_settings.gecko, {
      id: DEFAULT_ADDON_ID,
      strict_min_version: "140.0",
    });
  });

  it("only talks to the one deployment and asks for nothing else", () => {
    const manifest = renderManifest(template, config, "1.2.3");
    // storage for the token, scripting to hand the transit token to the
    // sign-in page, on that one deployment.
    assert.deepEqual(manifest.permissions, ["scripting", "storage"]);
    assert.equal(manifest.host_permissions.length, 1);
    assert.ok(!JSON.stringify(manifest).includes("<all_urls>"));
  });

  it("declares where updates come from when asked to", () => {
    const manifest = renderManifest(
      template,
      { ...config, updateUrl: "https://example.org/updates.json" },
      "1.2.3",
    );
    assert.equal(
      manifest.browser_specific_settings.gecko.update_url,
      "https://example.org/updates.json",
    );
  });

  it("leaves the template untouched", () => {
    const before = JSON.stringify(template);
    renderManifest(template, config, "1.2.3");
    assert.equal(JSON.stringify(template), before);
  });
});

describe("renderLocaleMessages", () => {
  it("has a description for every language the add-on is translated in", () => {
    const config = readBuildConfig({ THUNDERBIRD_APP_NAME: "Visio" });
    for (const language of ["fr", "en", "de"]) {
      const translation = require(
        `../src/locales/${language}/translation.json`,
      );
      const { extensionDescription } = renderLocaleMessages(
        translation,
        config,
      );
      assert.match(extensionDescription.message, /Visio/, language);
      assert.doesNotMatch(extensionDescription.message, /\{\{/, language);
    }
  });

  it("keeps a dollar sign in the name literal", () => {
    const messages = renderLocaleMessages(
      { extension: { description: "Use {{app_name}}" } },
      { appName: "Meet$1" },
    );
    assert.equal(messages.extensionDescription.message, "Use Meet$$1");
  });
});
