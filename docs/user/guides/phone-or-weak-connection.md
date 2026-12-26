# Joining from a phone or a weak connection

For anyone joining on a phone, on a poor network, or both.

## On a phone

Open the meeting link in your phone's browser. On an iPhone too, you can:

- talk;
- use your camera, and switch to the other one in **More Options** → **Switch camera**;
- chat, react and raise your hand.

What else works depends on the phone, see [Browser support](../features-controls.md#browser-support).

## No internet? Dial in

Where your Meet server offers it, each meeting has a phone number and a code, shown after **Call:** and **Code:** under the info button. Ask the host to put them in the invitation.

You join by voice once someone is already in the meeting from a browser.

<figure markdown="span">
  ![Info button](../../assets/info-button.png){ width="500" }
  <figcaption>The info button (ⓘ) shows the number and the code</figcaption>
</figure>

## Sound breaking up?

Turn on **Low connection mode**:

1. Open **More Options** → **Settings** → **Video**.
2. Under **Performance**, turn on **Low connection mode**.

Meet then sends your camera in low definition and receives the other cameras in low definition, so that the sound gets through. A shared screen keeps its quality, so that it stays readable.

After a bad stretch of connection, Meet offers the mode by itself: **Turn on low connection mode**. It never turns it on without you. If you accept, it offers to turn it off again once your connection has been stable for a while.

The mode lasts for the meeting. To lower the video in every meeting, set both resolutions to **Low definition** on the same tab instead: Meet remembers them in this browser.

<figure markdown="span">
  ![Video settings](../../assets/settings-page.png){ width="700" }
  <figcaption>Settings → Video: the resolution you send and the one you receive</figcaption>
</figure>

Still breaking up? Turn your camera off with the camera button: you stop sending video, and everyone still hears you.

More tips are in the [FAQ](../../faq.md#others-sound-choppy).

## Slow or hot computer?

Video is what works a computer hardest in a meeting. **Low CPU mode**, on the same tab, sends your camera in standard definition with fewer frames per second, and receives the other cameras in low definition.

Meet turns it on by itself when your device runs out of processing power, and tells you. **Keep original quality** refuses it for the rest of the meeting.

Like the low connection mode, it lasts for the meeting, and both can be on together.

## What Meet cannot do

- A phone cannot share its screen or show live subtitles.
- There is no audio-only mode: the lowest setting still receives video. In progress: [#1605](https://github.com/suitenumerique/meet/issues/1605).
- Callers by phone only hear and speak: no chat, no video, no shared screen.
