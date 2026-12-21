# Thunderbird add-on

Adds a control under the **Location** field of Thunderbird's calendar event
dialogs:

- **Add a link** creates a room on your Meet deployment, writes its link into
  the Location and adds [how to join](#what-it-writes-in-the-event) at the end
  of the description. It works on new events too, in a window or in a tab.
- **Join** opens the meeting in the system browser, wherever the Location or
  the description holds the address of a room of your deployment, including
  the read-only view of an event.

It needs Thunderbird 140 or later. The first time, the user signs in to Meet
in a popup, with the same flow as the [Outlook add-in](../outlook):
[Add-ons](https://documentation-meet.beta.numerique.gouv.fr/reference/external-api-addons/)
describes it.

## What it writes in the event

The Location gets the link, after anything already typed there. The
description gets this block, after anything already written there. It is in
the language of Thunderbird's interface when that is French, English or
German, and in French otherwise:

```text
────────────────────────────────────────
Join the LaSuite Meet meeting

https://meet.example.org/abc-defg-hij

Or call in (audio only)
(FR) +33 1 23 45 67 89
Code 123 456 7890#
────────────────────────────────────────
```

- The three lines about the phone are there when the deployment has
  [telephony](https://documentation-meet.beta.numerique.gouv.fr/reference/env-variables/#ROOM_TELEPHONY_ENABLED)
  on: they give its number, its default country and the PIN code of the room.
- The block has the same frame as the one the [Outlook add-in](../outlook)
  writes.
- An event that already holds the address of a room of your deployment, in
  its Location or in its description, shows **Join**. To get another meeting
  for it, remove the link from both. In a description, the address a
  hyperlink leads to counts as much as its text.
- Only a room counts: `https://meet.example.org/abc-defg-hij`, with or
  without a query and a fragment. Another page of the deployment is not a
  meeting. **Join** never opens one, and **Add a link** stays available next
  to it.
- A link pasted into the event while **Add a link** is still working, during
  the sign-in for instance, is the one the event keeps: nothing is added to
  it.

## How it is built

| Part                           | Runs in                                           | Does                                                                                                     |
| ------------------------------ | ------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `experiments/meeting-link/`    | Thunderbird itself, with full privileges          | Adds the control to the dialogs, reads and writes the Location and the description. No network, no token |
| `src/background/`              | The add-on's sandbox, as a Manifest V3 event page | Signs the user in, keeps the token, creates the room, checks a link before opening it                    |
| `src/transit/`, `src/success/` | The sign-in popup, served by the Meet deployment  | Take the sign-in to Meet and back, then hand the session over to the add-on                              |

Thunderbird has no WebExtension API for the event dialogs, hence the
[Experiment](https://developer.thunderbird.net/add-ons/mailextensions/experiments).
The header of
[`ext-meeting-link.js`](experiments/meeting-link/parent/ext-meeting-link.js)
lists what it relies on inside Thunderbird. This is not a stable API:
check it against each new major version, with the [manual test](#manual-test)
below. Where a dialog no longer matches, the add-on adds nothing to it.

### Sign-in

The add-on opens a popup on `transit.html` and injects into that page the
transit token of the
[sign-in flow](https://documentation-meet.beta.numerique.gouv.fr/reference/external-api-addons/).
The page then goes through Meet's sign-in, which ends on `success.html`.

The pages take nothing from their address or from another window. Keep it
that way: whoever gets a signed-in user to complete a sign-in with a transit
token receives a token for that user, so a page accepting one from a link
would hand any website a token for its visitors.

When `success.html` cannot hand the session over, it does not close: it says
so and writes why in the fragment of its own address, `#expired` or `#failed`.
The add-on reads that from the popup it opened, closes it and tells the user.
Closing the popup is otherwise all a page can do, and all a user giving up
does. This is what the user is told under the button, and what it means:

| Message                              | What happened                                                                                                                                                                                                                                                                                     |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Sign-in was cancelled.               | The user closed the popup                                                                                                                                                                                                                                                                         |
| Sign-in took too long.               | The backend no longer knew the sign-in when the user came back from the identity provider: it keeps one for two minutes, see [`ADDONS_TRANSIT_TOKEN_TTL`](https://documentation-meet.beta.numerique.gouv.fr/reference/env-variables/#add-ons). Or nothing happened in the popup for three minutes |
| Sign-in could not be completed.      | The backend refused or failed to complete it. Its answer to `/api/v1.0/addons/sessions/exchange/` is in its logs                                                                                                                                                                                  |
| An error occurred. Please try again. | Anything else, creating the room for instance. The console of the background script says what, see [Develop](#develop)                                                                                                                                                                            |

The manifest asks for `storage`, for `scripting`, to inject into the popup,
and for the origin of the one deployment the add-on is built for.

What stays on the computer:

- the token, in Thunderbird's memory. It is not written to the profile and is
  gone when Thunderbird quits. The backend decides what it allows and for how
  long: creating rooms, for two hours, unless
  [`ADDONS_TOKEN_SCOPE` and `ADDONS_TOKEN_TTL`](https://documentation-meet.beta.numerique.gouv.fr/reference/env-variables/#add-ons)
  say otherwise;
- the cookies of the user's sessions with Meet and with the identity provider,
  as in a browser. The next sign-in goes through the identity provider again:
  while its session lasts, the popup closes by itself.

## Build settings

An `.xpi` is built for one Meet deployment: its origin ends up in the
manifest's `host_permissions`, so the installed add-on can talk to that server
only. Set these when building:

| Variable                             | Default                                       | Use                                                                                        |
| ------------------------------------ | --------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `THUNDERBIRD_BASE_URL`               | `https://meet.127.0.0.1.nip.io`               | Origin of the Meet deployment, HTTPS and without a path                                    |
| `THUNDERBIRD_APP_NAME`               | `LaSuite Meet`                                | Name of the add-on and of the product in its labels                                        |
| `THUNDERBIRD_ENABLE_SOURCE_TRACKING` | `false`                                       | `true` adds `?from=thunderbird-addon` to the links                                         |
| `THUNDERBIRD_ADDON_ID`               | `meeting-link@meet.lasuite.numerique.gouv.fr` | Identifier of the add-on. Use your own when you distribute your own build                  |
| `THUNDERBIRD_UPDATE_URL`             | None                                          | HTTPS address of an [update manifest](#updates), for Thunderbird to update the add-on from |
| `THUNDERBIRD_ADDON_VERSION`          | Version in `package.json`                     | Version of the add-on, one to four numbers. Thunderbird only updates to a higher one       |

## Develop

The add-on talks to a Meet stack that has add-ons on and serves the sign-in
pages. The Tilt `dev-dinum` environment does both, at the default
`THUNDERBIRD_BASE_URL`: see
[Kubernetes with Tilt](https://documentation-meet.beta.numerique.gouv.fr/contributing/develop/#kubernetes-with-tilt)
and run `make start-tilt-dinum`.

```bash
cd src/addons/thunderbird
npm ci
# Rebuild dist/extension on every change
npm run watch
# In a second terminal: start Thunderbird with the add-on, on a new profile,
# and reload it when dist/extension changes
npm start
```

- `npm start` looks for Thunderbird in its usual place on macOS and Windows,
  and on the `PATH` elsewhere. Set `THUNDERBIRD_BIN` to use another one.
- That profile has no calendar yet: in the Calendar tab, enable the **Home**
  calendar, then create an event.
- The stack's certificate comes from mkcert. `npm start` tells Thunderbird to
  trust the certificate authorities of macOS or Windows, where
  `mkcert -install` put it. On Linux, import `"$(mkcert -CAROOT)/rootCA.pem"`
  in **Settings → Privacy & Security → Manage Certificates → Authorities**.
- To use your own profile instead, run `npm run build:dev` and load
  `dist/extension/manifest.json` from **Add-ons and Themes → ⚙ → Debug
  Add-ons → Load Temporary Add-on**. **Inspect**, on the same page, opens the
  console of the background script; the privileged script logs to the Error
  Console, <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>J</kbd>.
- The sign-in pages are built into the stack's frontend image: a change to
  `src/transit` or `src/success` shows once that image is rebuilt.

Before pushing:

| Command         | What it does                                                                                         |
| --------------- | ---------------------------------------------------------------------------------------------------- |
| `npm run lint`  | Runs ESLint                                                                                          |
| `npm run check` | Checks the formatting; `npm run format` fixes it                                                     |
| `npm test`      | Runs the unit tests, the privileged script included, against a DOM shaped like Thunderbird's dialogs |
| `npm run build` | Builds the add-on into `dist/extension` and the sign-in pages into `dist/web`                        |

### Manual test

The unit tests cannot tell whether Thunderbird's dialogs still look the way
the add-on expects. On each Thunderbird version you support, check that:

1. A new event shows **Add a link** under Location; clicking it opens the
   sign-in popup, which closes itself, then the link appears in the Location
   and the block above in the description.
2. **Save and Close** stores both: reopen the event, its Location holds the
   link, its description the block, and the dialog shows **Join**.
3. **Join** opens the meeting in the system browser.
4. With `calendar.item.editInTab` set in the Config Editor, a new event opens
   in a tab and step 1 still works.
5. Closing the popup before signing in gives the button back, with "Sign-in
   was cancelled."
6. Staying on the identity provider's page for more than two minutes before
   signing in gives the button back, with "Sign-in took too long."
7. After a minute without touching Thunderbird, **Add a link** still answers:
   Thunderbird has stopped the background script by then, and the click has to
   start it again.
8. On an event that already has a description, the block comes after it, and
   one Undo in the description takes it away.
9. With the keyboard alone, <kbd>Tab</kbd> goes from Location to the button,
   <kbd>Space</kbd> adds the link, and the focus is still on the button once
   it reads **Join**.
10. An invitation received from someone else shows **Join** when opened from
    the calendar, read-only: with the link in its Location, and with the link
    only behind a hyperlink of its description.
11. A link of your deployment that is not a room, its home page for instance,
    leaves **Add a link** in place.

## Package and distribute

```bash
THUNDERBIRD_BASE_URL=https://meet.example.org \
THUNDERBIRD_APP_NAME="Meet" \
npm run package
# dist/xpi/thunderbird-meeting-link-<version>.xpi
```

The version is the one of [`package.json`](package.json), unless
`THUNDERBIRD_ADDON_VERSION` gives another.

The deployment itself has to:

- have add-ons on, see
  [Add-ons](https://documentation-meet.beta.numerique.gouv.fr/reference/env-variables/#add-ons);
- have
  [`APPLICATION_BASE_URL`](https://documentation-meet.beta.numerique.gouv.fr/reference/env-variables/#APPLICATION_BASE_URL)
  set to the origin given as `THUNDERBIRD_BASE_URL`, without a path or a
  trailing slash: the links of the rooms come from it, and the add-on only
  writes the address of a room of its own deployment;
- serve the sign-in pages under `/addons/thunderbird/`. The
  [DINUM frontend image](../../../docker/dinum-frontend) does. With another
  image, serve `dist/web` there, with the headers of its
  [nginx configuration](../../../docker/dinum-frontend/nginx/default.conf).
  The Helm value `frontend.thunderbirdAddon` sets the name these pages show.

Then get the `.xpi` to your users:

- by hand: **Add-ons and Themes → ⚙ → Install Add-on From File**;
- on managed workstations, with Thunderbird's
  [enterprise policies](https://github.com/thunderbird/policy-templates):

  ```json
  {
    "policies": {
      "ExtensionSettings": {
        "meeting-link@meet.lasuite.numerique.gouv.fr": {
          "installation_mode": "force_installed",
          "install_url": "https://example.org/thunderbird/meet-0.1.0.xpi"
        }
      }
    }
  }
  ```

Thunderbird asks for "full, unrestricted access" when installing it, as for
every add-on that ships an Experiment.

Thunderbird 153 and later can block add-ons that ship an Experiment, with the
`extensions.experiments.suppressed` preference, off by default. Where it is
on, add the add-on's identifier to the comma-separated
`extensions.experiments.allowed` preference, in the Config Editor or with the
`Preferences` policy, keeping the identifiers already there.

### Builds from this repository

This repository does not publish any `.xpi`: each one carries the address of
a deployment, so each deployment builds and serves its own.
[suitenumerique/meet-addon-thunderbird-dinum](https://github.com/suitenumerique/meet-addon-thunderbird-dinum)
does it for DINUM's deployments and can be taken as an example: a workflow
builds the add-on with its settings and publishes the `.xpi` as a release.

This repository can tell such a repository when to build. With the variable
`THUNDERBIRD_ADDON_BUILD_REPOSITORY` (`owner/name`) and the secret
`THUNDERBIRD_ADDON_BUILD_TOKEN` set here, the workflow
`meet-thunderbird-addon-builds.yml` starts the workflow `build.yml` of that
repository, as a manual run would (`workflow_dispatch`): with an empty `tag`
input when a push to `main` changes the add-on, and with the tag on each
release tag.

Starting a workflow takes a token with write access to the Actions of that
repository: a fine-grained token limited to it, with the permission "Actions:
write" and no other. Such a token can start the workflows of that repository,
not change its code or publish a release directly.

### Updates

Thunderbird updates a self-distributed add-on from the address given in
`THUNDERBIRD_UPDATE_URL` at build time. Serve a manifest there listing your
builds:

```json
{
  "addons": {
    "meeting-link@meet.lasuite.numerique.gouv.fr": {
      "updates": [
        {
          "version": "0.1.0",
          "update_link": "https://example.org/thunderbird/meet-0.1.0.xpi",
          "update_hash": "sha256:<SHA-256 of that file>"
        }
      ]
    }
  }
}
```

The add-on runs with full privileges, and Thunderbird installs the updates
this manifest lists on its own: whoever can change the manifest can run code
in your users' Thunderbird. Protect that address like any software
distribution channel. With `update_hash`, which `sha256sum` or
`shasum -a 256` gives, Thunderbird also refuses a file that is not the one
you built. It matters when the files are stored somewhere else than the
manifest.
