const { t } = require("./i18n");

// The same frame as the Outlook add-in, which looks for these two lines when
// it removes a meeting from an event.
const SEPARATOR = "─".repeat(40);

function clean(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/\s+/g, " ").trim();
}

// International format for a French number, as the web app shows it. Any
// other number is given the way the deployment configured it.
function formatPhoneNumber(phoneNumber, country) {
  const phone = clean(phoneNumber);
  const compact = phone.replace(/[\s().-]/g, "");
  const french =
    /^\+33(\d{9})$/.exec(compact) ||
    (country === "FR" && /^0(\d{9})$/.exec(compact));
  if (!french) return phone;
  return french[1].replace(
    /^(\d)(\d{2})(\d{2})(\d{2})(\d{2})$/,
    "+33 $1 $2 $3 $4 $5",
  );
}

// What to type on the phone's keypad, "#" included: "123 456 7890#".
function formatPinCode(pinCode) {
  const pin = clean(pinCode).replace(/\s/g, "");
  if (!pin) return "";
  return `${pin.replace(/^(\d{3})(\d{3})(\d{4})$/, "$1 $2 $3")}#`;
}

// Lines of plain text for the event's description, an empty string for an
// empty line: how to join with the link and, where the deployment has
// telephony on, by phone.
function buildMeetingDetails(room, url) {
  const lines = [SEPARATOR, t("meeting_message.join"), "", url];

  const telephony = room?.telephony;
  const country = clean(telephony?.default_country).toUpperCase();
  const phone = formatPhoneNumber(telephony?.phone_number, country);
  const pin = formatPinCode(telephony?.pin_code);
  // Without a PIN the number leads nowhere: leave both out.
  if (telephony?.enabled !== false && phone && pin) {
    lines.push(
      "",
      t("meeting_message.phone_only"),
      /^[A-Z]{2}$/.test(country) ? `(${country}) ${phone}` : phone,
      t("meeting_message.pin_code", { pin }),
    );
  }

  lines.push(SEPARATOR);
  return lines;
}

module.exports = {
  SEPARATOR,
  buildMeetingDetails,
  formatPhoneNumber,
  formatPinCode,
};
