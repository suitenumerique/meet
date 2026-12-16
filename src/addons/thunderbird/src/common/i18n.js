const { APP_NAME } = require("./index");

const i18nextModule = require("i18next");
const i18next = i18nextModule.default || i18nextModule;

const fr = require("../locales/fr/translation.json");
const en = require("../locales/en/translation.json");
const de = require("../locales/de/translation.json");

async function initI18n(lng = navigator.language) {
  await i18next.init({
    lng,
    fallbackLng: "fr",
    interpolation: { escapeValue: false },
    resources: {
      fr: { translation: fr },
      en: { translation: en },
      de: { translation: de },
    },
  });
}

function t(key, vars) {
  return i18next.t(key, { app_name: APP_NAME, ...vars });
}

function translateUI() {
  // The pages are written with lang="fr", the fallback language.
  document.documentElement.lang = i18next.resolvedLanguage;

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });

  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
  });
}

module.exports = { initI18n, t, translateUI };
