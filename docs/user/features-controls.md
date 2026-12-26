# Features & Controls

Participants and hosts look up each control of a Meet meeting here, with the roles allowed to use it and the browsers that support it.

<figure markdown="span">
  ![Features Tour](../assets/feature-tour.gif)
  <figcaption>A tour of the meeting controls</figcaption>
</figure>

## The basics

| | Action |
|---|---|
| <img class="off-glb" src="../assets/icons/mic-line.svg" width="20" /> | Mute or unmute |
| <img class="off-glb" src="../assets/icons/video-on-line.svg" width="20" /> | Camera on or off |
| <img class="off-glb" src="../assets/icons/chat-1-line.svg" width="20" /> | [Chat](#chat) |
| <img class="off-glb" src="../assets/icons/screen-share.svg" width="20" /> | [Share your screen](#screen-sharing) |
| <img class="off-glb" src="../assets/icons/hand.svg" width="20" /> | [Raise your hand](#raised-hands) |
| <img class="off-glb" src="../assets/icons/phone-fill.svg" width="20" /> | Leave: the meeting goes on without you, see [When the meeting ends](../overview/how-meet-works.md#when-the-meeting-ends) |

The <img class="off-glb" src="../assets/icons/arrow-up-s-line.svg" width="20" /> beside the microphone and the camera picks the device. Every shortcut is in [Accessibility & Shortcuts](accessibility.md#keyboard).

## For hosts

The host and co-hosts can:

| Action | Where |
|---|---|
| Admit someone waiting | <img class="off-glb" src="../assets/icons/group-line.svg" width="20" /> **See everyone** → **Lobby**, or the pop-up |
| Mute someone | **See everyone** → the microphone beside the name |
| Remove someone | **See everyone** → menu beside the name → **Remove from the call**. They can come back as the [access level](#access-levels) allows |
| Choose who can join | <img class="off-glb" src="../assets/icons/admin-line.svg" width="20" /> **Open admin** → **Host settings**, see [Access levels](#access-levels) |
| Make co-host | **See everyone** → menu beside the name → **Make co-host**, signed-in participants only, see [Roles](#roles) |
| Mute everyone, lower all hands | **See everyone** → **Mute all microphones**, **Lower all hands** |
| Stop participants from using their microphone, camera or screen share, or from muting others | **Host settings**, see [Permissions](#permissions) |
| Let one participant keep their microphone, camera and screen share | **See everyone** → menu beside the name → **Make speaker**, see [Permissions](#permissions) |

Running a class or a large meeting? See [the guide](guides/large-meeting-host.md).

<div class="figure-row" markdown>
<figure markdown="span">
  ![Participants panel](../assets/participants-panel.png)
  <figcaption>The menu beside a name: Pin, Remove from the call, Make co-host</figcaption>
</figure>
<figure markdown="span">
  ![Host settings](../assets/admin-panel.png)
  <figcaption>Host settings: permissions and access</figcaption>
</figure>
</div>

### Permissions

| Action | Host | Co-host | Everyone else |
|---|---|---|---|
| Change the access level and host settings | ✅ | ✅ | ❌ |
| Make co-host or speaker, remove participants, mute everyone, lower all hands | ✅ | ✅ | ❌ |
| Admit from the waiting room | ✅ | ✅ | Signed in, in a room open to trusted people |
| Mute others, share screen, turn on microphone and camera | ✅ | ✅ | ✅ unless turned off in the host settings |
| Start or stop [recording and transcription](recording.md) | ✅ | ✅ | Signed in, in a room that is not **Restricted**, where the Meet server [allows it](#set-up-by-your-administrator) |
| Chat, react, raise hand | ✅ | ✅ | ✅ |
| [Delete the room](#deleted-rooms) | ✅ | ❌ | ❌ |

Meet has no button to turn off a single participant's camera.

**Make speaker** appears in the menu beside a name once the host settings turn off the microphone, the camera or the screen share. A speaker, signed in or not, uses them like a co-host, with no other power. Being speaker is not a [role](#roles) on the room and does not last: it ends with **Remove speaker role**, when they leave or their role changes, and once nothing is turned off anymore.

### Roles

| Role | Who |
|---|---|
| **Host** | Whoever created the room while signed in. *Owner* in the API |
| **Co-host** | A signed-in participant the host or a co-host promoted, from the participants panel. *Administrator* in the API |
| **Member** | No screen of the meeting gives it: whoever runs your Meet server sets it on the room's page of the admin site, `/admin/` → **Core → Rooms**. A co-host whose role is removed keeps it. Joins a **Restricted** room directly |

### Room access levels { #access-levels }

| Access level | Joins directly | Requests entry |
|---|---|---|
| **Open** | Anyone with the link | No one |
| **Open to trusted people** | Signed-in users | Everyone else |
| **Restricted** | People with a role on the room | Everyone else |

### Deleted rooms

- Meet has no delete button: a room is deleted by another application, through the [External API](../reference/external-api.md#deleting-a-room).
- Everyone in it is disconnected, and its link then says the meeting was deleted.
- Whoever runs your Meet server can also have old rooms deleted automatically, see [Room purge](../self-hosting/configuration/room-purge.md).

## More in the call

| Feature | Where | Notes |
|---|---|---|
| Reactions | <img class="off-glb" src="../assets/icons/emotion-line.svg" width="20" /> **Send reaction** | |
| Pin a participant | Hover their video → **Pin** | |
| Fullscreen | ⋯ **More Options** → **Fullscreen** | |
| Picture-in-picture | **More Options** → **Picture-in-picture** | |
| Backgrounds and effects | The <img class="off-glb" src="../assets/icons/arrow-up-s-line.svg" width="20" /> beside the camera, **More Options**, or the pre-join screen | Blur or an image, your own included. Signed in, it is kept for later meetings, where [allowed](#set-up-by-your-administrator) |
| Subtitles *(beta)* | <img class="off-glb" src="../assets/icons/closed-captioning-line.svg" width="20" /> **Show subtitles** | See [Real-time subtitles](recording.md#real-time-subtitles) |
| Phone dial-in | The ⓘ info button | See [Phone dial-in](#phone-dial-in) |
| Switch camera | On a phone, **More Options** → **Switch camera** | |
| Change your name | **More Options** → **Settings** → **Profile** | |

<div class="figure-row" markdown>
<figure markdown="span">
  ![Backgrounds and effects panel](../assets/background-effects.png)
  <figcaption>Backgrounds and effects: blur or an image</figcaption>
</figure>
<figure markdown="span">
  ![Picture-in-picture window](../assets/picture-in-picture.png)
  <figcaption>Picture-in-picture: a floating window</figcaption>
</figure>
</div>

<figure markdown="span">
  ![Reactions toolbar](../assets/reactions-toolbar.png){ width="700" }
  <figcaption>The reactions toolbar</figcaption>
</figure>

### Chat

<figure markdown="span">
  ![Sending a chat message](../assets/getting-started-chat.gif){ width="700" }
  <figcaption>Sending a chat message</figcaption>
</figure>

- Messages go to everyone; there are no private messages.
- Nothing is kept after the meeting, unless a transcription is running and your Meet server saves the chat with it.

### Screen sharing

<figure markdown="span">
  ![Sharing a screen](../assets/screen-share.gif){ width="700" }
  <figcaption>Share screen → pick a tab, keep Share with tab audio on, and share</figcaption>
</figure>

- Several people can share at once, and you can zoom into someone else's share.
- To share sound, pick a tab and keep **Share with tab audio** on. Sound from a window or a whole screen depends on your browser, see [Browser support](#browser-support).

### Raised hands

<figure markdown="span">
  ![Raising a hand](../assets/getting-started-raise-hand.gif){ width="700" }
  <figcaption>Raising a hand marks your video</figcaption>
</figure>

- Hands queue in the order they went up.
- Speaking lowers your hand, unless you click **Keep hand raised**.

### Phone dial-in

- Dial the number shown under the ⓘ info button, then enter the code shown after **Code:**.
- Callers have audio only, and can join only once someone is in the meeting from a browser.

## Browser support

Every browser, iPhone included, can join, talk, use the camera, chat, react and raise a hand. Only these features differ:

| | Share screen | Its sound | Picture-in-picture | Speaker choice | Noise suppression | Fullscreen |
|---|---|---|---|---|---|---|
| Chrome, Edge | ✅ | From a tab | ✅ | ✅ | ✅ | ✅ |
| Firefox | ✅ | ❌ | From version 151 | ✅ | ✅ | ✅ |
| Safari on a Mac | ✅ | ❌ | ❌ | ❌ | ✅ | ✅ |
| Android phone | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ |
| iPhone | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |

On a Mac, allow your browser to record the screen in **System Settings → Privacy & Security**. On a phone or a weak connection, see [the guide](guides/phone-or-weak-connection.md).

## Settings

<figure markdown="span">
  ![Settings page](../assets/settings-page.png)
  <figcaption>The Settings dialog in a meeting, on its Video tab</figcaption>
</figure>

In a meeting, open **More Options** → **Settings**.

Everything there stays in the browser you set it in, your name included. Only the language is also saved to your account, once you are signed in, and the low CPU and low connection modes last for the meeting only.

| Tab | What you can change |
|---|---|
| Profile | Your name |
| Audio | Microphone, speakers, noise suppression *(beta)* |
| Video | Camera, resolution, and the [low CPU and low connection modes](guides/phone-or-weak-connection.md#sound-breaking-up) |
| General | Language, leaving when alone, joining large meetings muted |
| Notifications | Sounds |
| Shortcuts | The list of [keyboard shortcuts](accessibility.md#keyboard) |
| Transcription | The meeting language, for the host and co-hosts |
| Recording | The recording quality, for the host and co-hosts, where [allowed](#set-up-by-your-administrator) |
| Accessibility | Fonts, [caption style](guides/deaf-hard-of-hearing.md#live-subtitles), reactions read aloud |

A signed-in user can change their name only where the Meet server allows it.

On the home page, the settings button sets the language. Once you are signed in, it also sets who can join the rooms you create and what participants may publish there. These choices do not apply to a room the Outlook add-in or another application creates for you.

## Set up by your administrator

A feature missing from your meeting may be off on your Meet server.

| Feature | Default | Guide for administrators |
|---|---|---|
| Recording | Needs setup | [Recording](../self-hosting/configuration/recording.md) |
| Recording by any signed-in participant | On | [Recording](../self-hosting/configuration/recording.md#who-can-record) |
| Choosing the recording quality | Off | [Recording encoding](../self-hosting/configuration/recording.md#configuring-recording-encoding) |
| Transcription and AI summary *(beta)* | Needs setup | [AI Transcription](../self-hosting/configuration/transcription.md) |
| Real-time subtitles *(beta)* | Needs setup | [Real-time Subtitles](../self-hosting/configuration/subtitles.md) |
| Phone dial-in | Needs setup | [Telephony](../self-hosting/configuration/telephony.md) |
| Uploaded backgrounds | Off | [Environment Variables](../reference/env-variables.md#custom-backgrounds) |
| Meeting-room devices (Roomkit) *(beta)* | Off | [Environment Variables](../reference/env-variables.md#roomkit-meeting-room-sip-devices) |
| [Outlook](https://github.com/suitenumerique/meet/tree/main/src/addons/outlook) and [Thunderbird](https://github.com/suitenumerique/meet/tree/main/src/addons/thunderbird) add-ons, other applications | Needs setup | [Outlook Add-in](../self-hosting/configuration/outlook-addin.md), [Add-ons](../reference/external-api-addons.md#available-add-ons), [External API](../reference/external-api.md) |
| **Test your configuration**, in the page footer | Off | [Environment Variables](../reference/env-variables.md#connection-test) |
