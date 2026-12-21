// Shared settings of the `web-ext` commands behind `npm start` and
// `npm run package`.

const os = require("node:os");

const { name } = require("./package.json");

// web-ext drives Firefox by default: point it at Thunderbird instead.
// Override with THUNDERBIRD_BIN when it is installed somewhere else.
const THUNDERBIRD_BINARIES = {
  darwin: "/Applications/Thunderbird.app/Contents/MacOS/thunderbird",
  win32: String.raw`C:\Program Files\Mozilla Thunderbird\thunderbird.exe`,
};

module.exports = {
  sourceDir: "dist/extension",
  artifactsDir: "dist/xpi",
  build: {
    filename: `${name}-{version}.xpi`,
    overwriteDest: true,
  },
  run: {
    firefox:
      process.env.THUNDERBIRD_BIN ||
      THUNDERBIRD_BINARIES[os.platform()] ||
      "thunderbird",
    pref: [
      // Trust the certificate authorities of the operating system, which is
      // where `mkcert -install` puts the one behind the local HTTPS stack
      // (macOS and Windows only; on Linux import rootCA.pem in Thunderbird).
      "security.enterprise_roots.enabled=true",
    ],
  },
};
