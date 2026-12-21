const { applyAppName } = require("../common/helpers");
const { initI18n, translateUI } = require("../common/i18n");

// This page only waits. The add-on that opened it hands it the transit token
// and sends it on to the sign-in, see src/common/transitWindow.js. It takes
// nothing from its address or from another window: a link to it does nothing.
async function main() {
  await initI18n();
  applyAppName();
  translateUI();
}

main().catch((err) => console.error(err));
