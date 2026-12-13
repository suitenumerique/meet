const { BASE_URL, ENABLE_SOURCE_TRACKING } = require("./index");

function appendTrackingParams(url) {
  if (!ENABLE_SOURCE_TRACKING) return url;
  const u = new URL(url);
  u.searchParams.set("from", "thunderbird-addon");
  return u.toString();
}

// A Location and a description are free text anyone sending an invitation
// controls. Before opening what the Join button hands over, make sure it is
// a web link to the Meet deployment this add-on was built for.
function isTrustedMeetingUrl(url) {
  try {
    const candidate = new URL(url);
    return (
      ["https:", "http:"].includes(candidate.protocol) &&
      candidate.origin === new URL(BASE_URL).origin
    );
  } catch {
    return false;
  }
}

// The link of the created room, as written in the event's Location field and
// in its description (see meetingDetails.js). The backend builds it from its
// APPLICATION_BASE_URL setting: say so when that is what is wrong, the
// privileged script would only refuse the link without a word.
function buildLocationValue(room) {
  if (!room?.url) {
    throw new Error(
      "The room has no link: APPLICATION_BASE_URL is not set on the backend",
    );
  }
  if (!isTrustedMeetingUrl(room.url)) {
    throw new Error(
      `The room's link, ${room.url}, is not on ${BASE_URL}: the backend's ` +
        "APPLICATION_BASE_URL has to be the origin this add-on was built for",
    );
  }
  return appendTrackingParams(room.url);
}

module.exports = { buildLocationValue, isTrustedMeetingUrl };
