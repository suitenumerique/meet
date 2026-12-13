const { BASE_URL, ENABLE_SOURCE_TRACKING } = require("./index");

// What the web application writes as the path of a room and accepts back:
// roomIdPattern in src/frontend/src/features/rooms/utils/isRoomValid.ts. The
// backend names the rooms it creates the same way.
const ROOM_ID_PATTERN = "[a-z]{3}-[a-z]{4}-[a-z]{3}";
const ROOM_ID = new RegExp(`^${ROOM_ID_PATTERN}$`);

function appendTrackingParams(url) {
  if (!ENABLE_SOURCE_TRACKING) return url;
  const u = new URL(url);
  u.searchParams.set("from", "thunderbird-addon");
  return u.toString();
}

/**
 * The address of a room of the Meet deployment this add-on was built for,
 * written the way the web application opens it, or null for anything else.
 *
 * A Location and a description are free text anyone sending an invitation
 * controls. Being on the deployment is not enough: its other pages are not
 * meetings, and some do things when opened. Same reading as extractRoomId()
 * in the web application: a room identifier for only path, with or without
 * a trailing slash; the query and the fragment are kept.
 */
function roomUrl(value) {
  if (typeof value !== "string") {
    return null;
  }
  let url;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  const base = new URL(BASE_URL);
  if (
    url.protocol !== base.protocol ||
    url.origin !== base.origin ||
    url.username ||
    url.password
  ) {
    return null;
  }
  const path = url.pathname.slice(1);
  const roomId = path.endsWith("/") ? path.slice(0, -1) : path;
  if (!ROOM_ID.test(roomId)) {
    return null;
  }
  return `${base.origin}/${roomId}${url.search}${url.hash}`;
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
  const url = roomUrl(room.url);
  if (!url) {
    throw new Error(
      `The room's link, ${room.url}, is not the address of a room on ` +
        `${BASE_URL}: the backend's APPLICATION_BASE_URL has to be that ` +
        "origin, without a path or a trailing slash",
    );
  }
  return appendTrackingParams(url);
}

module.exports = { ROOM_ID_PATTERN, buildLocationValue, roomUrl };
