# Add-ons

An add-in runs inside another application, such as Outlook or Thunderbird, and gets an [External API](external-api.md#getting-a-token) token for its user by having them sign in to Meet in a popup.

The session endpoints under `/api/v1.0/addons/sessions/` need [`ADDONS_ENABLED=True`](env-variables.md#add-ons) and answer 404 without it. Both add-ons write the `url` of the room they create, so [`APPLICATION_BASE_URL`](env-variables.md#APPLICATION_BASE_URL) has to be set as well, to the origin Meet is opened at, without a trailing slash: `https://meet.example.com`.

## Available add-ons

| Add-on | What it does | Status |
|---|---|---|
| [Outlook](https://github.com/suitenumerique/meet/tree/main/src/addons/outlook) | Adds a meeting link to an Outlook email or calendar event | Available: [serve it](../self-hosting/configuration/outlook-addin.md) |
| [Thunderbird](https://github.com/suitenumerique/meet/tree/main/src/addons/thunderbird) | Adds a meeting link to a Thunderbird calendar event | Available: [build and serve it](https://github.com/suitenumerique/meet/blob/main/src/addons/thunderbird/README.md#package-and-distribute) |
| Zimbra | Adds a meeting link to a Zimbra calendar event | Requested: [#618](https://github.com/suitenumerique/meet/issues/618) |

The Thunderbird add-on is built for one Meet server and installed from a file. Its [README](https://github.com/suitenumerique/meet/blob/main/src/addons/thunderbird/README.md) covers building it, the pages your server has to serve for its sign-in popup, and getting it to your users.

## Authentication flow

```mermaid
sequenceDiagram
    participant Addon as Add-in
    participant Backend as Meet Backend
    participant Dialog as Auth Dialog<br/>(popup)
    participant User

    Addon->>Backend: POST /api/v1.0/addons/sessions/init/
    Backend-->>Addon: transit_token, csrf_token<br/>(+ HttpOnly cookie: addonsSid)
    
    Addon->>Dialog: Open popup with transit_token
    Dialog->>User: Redirect to OIDC login
    User->>Dialog: Authenticate
    Dialog->>Backend: POST /api/v1.0/addons/sessions/exchange/<br/>(with transit_token)
    Backend-->>Dialog: OK
    Dialog->>Addon: Close popup
    
    loop Poll until authenticated
        Addon->>Backend: POST /api/v1.0/addons/sessions/poll/<br/>(csrf_token + addonsSid cookie)
        Backend-->>Addon: 202 Accepted {"state": "pending"}
    end
    
    Addon->>Backend: POST /api/v1.0/addons/sessions/poll/
    Backend-->>Addon: 200 OK {access_token, ...}<br/>(clears cookie)
    
    Addon->>Backend: POST /external-api/v1.0/rooms/<br/>Authorization: Bearer {access_token}
    Backend-->>Addon: Room created
```

## Step 1: Initialize session

```http
POST /api/v1.0/addons/sessions/init/
```

**Response, 201:**
```json
{
  "transit_token": "abc123...",
  "csrf_token": "def456..."
}
```

The backend sets an `HttpOnly`, `Secure`, `SameSite=None` cookie named `addonsSid`.

## Step 2: Exchange transit token

The popup's callback page calls this endpoint once the user has signed in. The call needs the user's Meet session, so the callback must be a Meet page: without the session, the endpoint returns 401.

```http
POST /api/v1.0/addons/sessions/exchange/
Content-Type: application/json
```

```json
{
  "transit_token": "abc123..."
}
```

**Response, 200:**
```json
{"status": "ok"}
```

This binds a token for the signed-in user to the session. A transit token works once: replaying it returns 400.

!!! warning "Only the add-in may hand the transit token to the callback page"

    Whoever started the session receives the token of whoever completes this step. A callback page that took a transit token from its address, or from any window, would let a website obtain a token for a signed-in visitor. The Outlook add-in sends the transit token to the dialog it opened, and the Thunderbird add-on injects it into the popup it opened.

## Step 3: Poll for access token

```http
POST /api/v1.0/addons/sessions/poll/
X-CSRFToken: def456...
Cookie: addonsSid=...
```

**While pending, 202:**
```json
{"state": "pending"}
```

**When ready, 200:**
```json
{
  "state": "authenticated",
  "access_token": "eyJhbGci...",
  "token_type": "Bearer",
  "expires_in": 7200,
  "scope": "rooms:create"
}
```

The session is deleted and the cookie cleared after this final read.
