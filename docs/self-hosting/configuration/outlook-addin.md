# Outlook Add-in

The Outlook add-in adds a button to Outlook that creates a Meet room and writes its link into the email or calendar event.

Serving it takes three things:

1. [Backend settings](#backend) that turn the add-ons on.
2. [A frontend image](#image) that holds the add-in and the nginx rules to serve it.
3. [Two files](#files), `config.js` and `manifest.xml`, that carry your name and your URL.

[DINUM](https://www.numerique.gouv.fr/) serves it this way for [Visio](https://visio.numerique.gouv.fr/): its files are the examples below.

## Backend settings { #backend }

| Variable | Value |
|---|---|
| [`EXTERNAL_API_ENABLED`](../../reference/env-variables.md#EXTERNAL_API_ENABLED) | `True`: the add-in creates rooms through the [external API](../../reference/external-api.md) |
| [`ADDONS_ENABLED`](../../reference/env-variables.md#ADDONS_ENABLED) | `True` |
| [`ADDONS_TOKEN_SECRET_KEY`](../../reference/env-variables.md#ADDONS_TOKEN_SECRET_KEY) | A random secret, such as the output of `openssl rand -hex 32` |
| [`ADDONS_CSRF_SECRET`](../../reference/env-variables.md#ADDONS_CSRF_SECRET) | Another random secret |

## Frontend image { #image }

The community image, `lasuite/meet-frontend`, holds neither the add-in's pages and icons nor the nginx rules to serve them. Build an image that adds both, as DINUM's [`Dockerfile`](https://github.com/suitenumerique/meet/blob/main/docker/dinum-frontend/Dockerfile) does in its `addons-builder` stage.

From the community image, at the root of the repository:

```dockerfile title="Dockerfile"
# Build the add-in
FROM node:22-alpine AS outlook-addin
WORKDIR /home/addons/outlook
COPY src/addons/outlook/package.json src/addons/outlook/package-lock.json ./
RUN npm ci
COPY src/addons/outlook/ .
# Your icons, under the names and sizes of the default ones
# COPY my-icons/ ./assets/
RUN npx webpack --mode production

# Add it to the community image, at the version you deploy
FROM lasuite/meet-frontend:latest
COPY --from=outlook-addin /home/addons/outlook/dist /usr/share/nginx/html/addons/outlook
COPY docker/dinum-frontend/nginx/default.conf /etc/nginx/conf.d/default.conf
```

**The nginx rules.** DINUM's [`default.conf`](https://github.com/suitenumerique/meet/blob/main/docker/dinum-frontend/nginx/default.conf) is the community one with the add-in's `location` blocks. They let any origin fetch the manifest and the icons, and send the pages with a Content Security Policy: only Microsoft's domains may frame them, and nginx replaces `NONCE_PLACEHOLDER`, which the build writes on each script tag, with the nonce of the request.

**The icons.** Outlook shows `icon-*.png` on the add-in and its main button, and `settings-*.png` on the settings button. The number in each name is the size in pixels. Replace the files of [`src/addons/outlook/assets`](https://github.com/suitenumerique/meet/tree/main/src/addons/outlook/assets) with the `COPY` line above.

!!! warning
    The pane's sign-in button is the [ProConnect](https://www.proconnect.gouv.fr/) one, whatever your identity provider. It is not a file you can replace: its image is embedded in [`taskpane.css`](https://github.com/suitenumerique/meet/blob/main/src/addons/outlook/src/taskpane/taskpane.css), and its label and help link are in [`taskpane.html`](https://github.com/suitenumerique/meet/blob/main/src/addons/outlook/src/taskpane/taskpane.html) and the [`locales`](https://github.com/suitenumerique/meet/tree/main/src/addons/outlook/src/locales). Edit these before the build. The add-in does not yet make this button configurable.

## config.js and manifest.xml { #files }

nginx serves both from `/usr/share/nginx/html/addons/outlook/`. Mount them into the frontend container, or copy them into your image.

**`config.js`** holds the settings the add-in's pages read when they load:

```js title="config.js"
window.__APP_CONFIG__ = {
  // Meet's public URL, without a trailing slash
  BASE_URL: "https://meet.example.com",
  // The name shown in the pane and in the inserted text
  APP_NAME: "Acme Meet",
  // "true" adds ?from=outlook-addin to each inserted link
  ENABLE_SOURCE_TRACKING: "false",
  // Optional: the URL of a feedback link at the foot of the pane
  FEEDBACK_FORM: ""
};
```

**`manifest.xml`** is what Outlook installs: the add-in's ID, name, buttons, and the URLs of its pages and icons. Render it from the chart's [template](https://github.com/suitenumerique/meet/blob/main/src/helm/meet/files/outlook-manifest.xml.tpl):

```bash
sed -e 's|{{ .id }}|<your UUID>|g' \
    -e 's|{{ .appName }}|Acme Meet|g' \
    -e 's|{{ .baseUrl }}|https://meet.example.com/addons/outlook|g' \
    src/helm/meet/files/outlook-manifest.xml.tpl > manifest.xml
```

Outlook identifies the add-in by its ID: generate one with `uuidgen` and keep it. The description, `SupportUrl` and `DefaultLocale` are yours to edit in the result.

**Polycom token.** Appending `?polycom=true` to both `Commands.Url` and `Taskpane.Url` in the rendered manifest (`.../commands.html?polycom=true` and `.../taskpane.html?polycom=true`) makes the add-in insert a hidden, Base64-encoded Polycom VMR token in each meeting invitation, so compatible video endpoints can auto-dial from it. It's off by default; both URLs need the param, since the ribbon button and the task pane load separate pages.

**With the Helm chart**, the `frontend.outlookAddon` values render both files, as the ConfigMaps `outlook-addon-config` and `outlook-addon-manifest`. The chart does not mount them: `frontend.extraVolumes` and `frontend.extraVolumeMounts` do, as in [DINUM's values](https://github.com/suitenumerique/meet/blob/main/src/helm/env.d/dev-dinum/values.meet.yaml.gotmpl).

## Check and install { #install }

```bash
# The manifest: an <OfficeApp> document
curl -s https://meet.example.com/addons/outlook/manifest.xml | head -n 3

# The settings: your name and your URL
curl -s https://meet.example.com/addons/outlook/config.js
```

nginx answers an unknown path with Meet's own page: HTML here means the file is missing.

Then give Outlook the manifest. An administrator [deploys it](https://learn.microsoft.com/en-us/microsoft-365/admin/manage/office-addins) to an organization from the Microsoft 365 admin center. For a test, [sideload it](https://learn.microsoft.com/en-us/office/dev/add-ins/outlook/sideload-outlook-add-ins-for-testing) into one mailbox.

## How it works

```mermaid
sequenceDiagram
    participant User
    participant Outlook
    participant Pages as Add-in pages
    participant Meet as Meet backend

    User->>Outlook: Click "Add a link"
    Outlook->>Pages: Run commands.html

    alt No valid token saved in the mailbox
        Pages->>User: Sign-in dialog
        User->>Meet: Sign in through OIDC
        Meet-->>Pages: Access token
    end

    Pages->>Meet: POST /external-api/v1.0/rooms/
    Meet-->>Pages: The room's link, phone number and PIN
    Pages->>Outlook: Write them in the email or event
```

- **Signing in** follows the [add-ons authentication flow](../../reference/external-api-addons.md#authentication-flow). The token is saved in the mailbox, and the user signs in again once [`ADDONS_TOKEN_TTL`](../../reference/env-variables.md#ADDONS_TOKEN_TTL) has passed.
- **The room** is created with the external API's defaults. In a calendar event its link also becomes the location.
- **The domain.** Meet's own domain serves the add-in, under `/addons/outlook/`. This is how it was designed for DINUM's instance: the add-in builds its pages' addresses from `BASE_URL`, and the sign-in ends on a page that uses the Meet session. The constraint could probably be relaxed.
