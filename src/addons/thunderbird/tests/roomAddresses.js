// What both halves of the add-on must make of an address found in an event:
// the background script, which opens it (roomUrl() in
// src/common/meetingLink.js), and the privileged script, which decides
// between "Add" and "Join" (findMeetingUrl() in ext-meeting-link.js). They
// parse addresses with different tools: this table keeps them in step.

const BASE_URL = "https://meet.example.org";
const ROOM = `${BASE_URL}/abc-defg-hij`;

// [as written in the event, as opened in the browser]
const ROOMS = [
  [ROOM, ROOM],
  [`${ROOM}/`, ROOM],
  [`${ROOM}?from=thunderbird-addon`, `${ROOM}?from=thunderbird-addon`],
  [`${ROOM}#key=AbC_123-x`, `${ROOM}#key=AbC_123-x`],
  [`${ROOM}/?a=1&b=2#c`, `${ROOM}?a=1&b=2#c`],
  ["https://MEET.Example.org/abc-defg-hij", ROOM],
  ["HTTPS://meet.example.org/abc-defg-hij", ROOM],
  ["https://meet.example.org:443/abc-defg-hij", ROOM],
  // What the parsers themselves resolve before the path is looked at.
  [`${BASE_URL}/x/../abc-defg-hij`, ROOM],
];

const NOT_ROOMS = [
  // Other pages of the deployment: not meetings, and some act when opened.
  BASE_URL,
  `${BASE_URL}/`,
  `${BASE_URL}/test-connection`,
  `${BASE_URL}/legal-terms`,
  `${BASE_URL}/api/v1.0/logout`,
  `${BASE_URL}/api/v1.0/authenticate/?returnTo=https://evil.example/`,
  `${BASE_URL}/addons/thunderbird/success.html`,
  `${BASE_URL}/recording/abc-defg-hij`,
  `${BASE_URL}/abc-defg-hij/abc-defg-hij`,
  `${BASE_URL}/abc-defg-hij//`,
  `${BASE_URL}//abc-defg-hij`,
  `${BASE_URL}/?room=abc-defg-hij`,
  `${BASE_URL}/#abc-defg-hij`,
  // Not the way a room is named.
  `${BASE_URL}/ABC-DEFG-HIJ`,
  `${BASE_URL}/abcdefghij`,
  `${BASE_URL}/abc-defg-hi1`,
  `${BASE_URL}/abc-defg-hijk`,
  `${BASE_URL}/ab-defg-hij`,
  `${BASE_URL}/abc_defg_hij`,
  `${BASE_URL}/%61bc-defg-hij`,
  `${BASE_URL}/abc-defg-hij;v=1`,
  `${BASE_URL}/abc-defg-hij%2F`,
  `${BASE_URL}/abc-defg-hij%00`,
  // Not the deployment.
  "https://meet.example.org.evil.example/abc-defg-hij",
  "https://meet.example.org@evil.example/abc-defg-hij",
  "https://evil.example/?next=https://meet.example.org/abc-defg-hij",
  "https://evil.example/#https://meet.example.org/abc-defg-hij",
  "https://evil.example/https://meet.example.org/abc-defg-hij",
  String.raw`https://meet.example.org\@evil.example/abc-defg-hij`,
  "https://evil@meet.example.org/abc-defg-hij",
  "https://user:password@meet.example.org/abc-defg-hij",
  "http://meet.example.org/abc-defg-hij",
  "https://meet.example.org:8443/abc-defg-hij",
  "https://meet.example.org./abc-defg-hij",
  "https://xn--met-9la.example.org/abc-defg-hij",
  // Not a web address at all.
  "//meet.example.org/abc-defg-hij",
  "meet.example.org/abc-defg-hij",
  "abc-defg-hij",
  "javascript:alert(1)",
  "file:///etc/passwd",
  "blob:https://meet.example.org/abc-defg-hij",
  "data:text/html,https://meet.example.org/abc-defg-hij",
  "Salle B12",
  "",
];

module.exports = { BASE_URL, NOT_ROOMS, ROOM, ROOMS };
