import type { PublishProfile } from './profiles'

/**
 * `scalabilityMode` is missing from the DOM typings, and `maxFrameRate` is the
 * misspelled twin of `maxFramerate` that livekit-client writes for Firefox.
 */
export type Encoding = RTCRtpEncodingParameters & {
  scalabilityMode?: string
  maxFrameRate?: number
}

/**
 * How livekit-client laid out the encodings of a camera sender:
 * - `single`: one encoding. VP9 and AV1 on Chromium, with the SVC layers inside
 *   it, or any codec published without simulcast.
 * - `simulcast`: one encoding per layer, from the smallest, `q`, to the
 *   largest. VP8 and H264, so every Firefox, which is not offered VP9.
 * - `legacySvc`: one encoding per SVC layer, from the largest, `f`, to the
 *   smallest. VP9 on Safari.
 */
export type EncodingLayout = 'single' | 'simulcast' | 'legacySvc'

/**
 * Goes by the rid of the first encoding, which every browser hands back, and
 * not by `scalabilityMode`, which Safari may not. Several encodings that do
 * not start with the smallest one get the cautious treatment of legacy SVC.
 */
export const detectLayout = (encodings: Encoding[]): EncodingLayout => {
  if (encodings.length <= 1) return 'single'
  return encodings[0].rid === 'q' ? 'simulcast' : 'legacySvc'
}

/** The fields a performance mode writes on an encoding. */
const MANAGED_FIELDS = [
  'active',
  'scaleResolutionDownBy',
  'maxBitrate',
  'maxFramerate',
  'maxFrameRate',
] as const

export type ManagedEncoding = Pick<Encoding, (typeof MANAGED_FIELDS)[number]>

export const pickManaged = (encoding: Encoding): ManagedEncoding => ({
  active: encoding.active,
  scaleResolutionDownBy: encoding.scaleResolutionDownBy,
  maxBitrate: encoding.maxBitrate,
  maxFramerate: encoding.maxFramerate,
  maxFrameRate: encoding.maxFrameRate,
})

// A browser may hand a scale back with fewer digits than it was given.
const isSameValue = (a: unknown, b: unknown) =>
  typeof a === 'number' && typeof b === 'number'
    ? Math.abs(a - b) < 0.01
    : a === b

export const isSameManaged = (a: ManagedEncoding, b: ManagedEncoding) =>
  MANAGED_FIELDS.every((field) => isSameValue(a[field], b[field]))

/**
 * Keeps the baseline, the values to restore, in step with the sender.
 *
 * We are not the only one writing to it: dynacast turns layers on and off as
 * people start and stop watching, and livekit-client computes every encoding
 * again when the camera changes size. A field that no longer holds what we
 * wrote was written by them since, and their value is the one to go back to.
 */
export const updateBaseline = (
  baseline: ManagedEncoding[] | undefined,
  applied: ManagedEncoding[] | undefined,
  current: Encoding[]
): ManagedEncoding[] => {
  if (!baseline || !applied || baseline.length !== current.length) {
    return current.map(pickManaged)
  }
  return current.map((encoding, idx) => {
    const next = { ...baseline[idx] }
    MANAGED_FIELDS.forEach((field) => {
      if (!isSameValue(encoding[field], applied[idx][field])) {
        Object.assign(next, { [field]: encoding[field] })
      }
    })
    return next
  })
}

/**
 * Firefox keeps encoding a layer set to `active: false`: starve the layers we
 * park of pixels, frames and bits. These are the very values livekit-client
 * writes when dynacast turns a layer off, and no other, so that it undoes them
 * as it undoes its own when dynacast turns the layer back on.
 */
const FIREFOX_PARKED_LAYER = {
  scaleResolutionDownBy: 4,
  maxBitrate: 10,
  maxFrameRate: 2,
} as const

const minDefined = (a?: number, b?: number) => {
  if (a === undefined) return b
  if (b === undefined) return a
  return Math.min(a, b)
}

const maxDefined = (values: Array<number | undefined>) => {
  const defined = values.filter((v): v is number => v !== undefined)
  return defined.length ? Math.max(...defined) : undefined
}

export type CaptureContext = {
  /** Short side of the captured picture. Unknown until the camera delivers. */
  captureShortSide?: number
  isFirefox: boolean
}

/** Scale that brings the capture down to the profile, never below `floor`. */
const scaleFor = (
  floor: number | undefined,
  profile: PublishProfile,
  { captureShortSide }: CaptureContext
) => {
  if (!profile.maxHeight || !captureShortSide) return floor
  const needed = Math.round((captureShortSide / profile.maxHeight) * 100) / 100
  return needed > (floor ?? 1) ? needed : floor
}

/**
 * The encodings a sender should have under `profile`.
 *
 * Computed from the baseline rather than from the current values, so that it
 * gives the same answer however many times it is applied, and follows the
 * profile when it loosens as well as when it tightens.
 *
 * `active` is dynacast's: it pauses the camera nobody watches. We never turn a
 * layer on, and only turn off the simulcast layers we park.
 */
export const capEncodings = (
  current: Encoding[],
  baseline: ManagedEncoding[],
  profile: PublishProfile,
  context: CaptureContext
): Encoding[] => {
  const layout = detectLayout(current)

  if (layout === 'legacySvc') {
    // The scale of a legacy SVC layer cannot be set, and its layers depend on
    // each other: only lower the framerate, and the bitrate of them all by
    // what brings the first one, which carries the whole stream, to the cap.
    const fullBitrate = baseline[0].maxBitrate
    const factor =
      fullBitrate && profile.maxBitrate
        ? Math.min(1, profile.maxBitrate / fullBitrate)
        : 1
    return current.map((encoding, idx) => ({
      ...encoding,
      maxFramerate: minDefined(
        baseline[idx].maxFramerate,
        profile.maxFramerate
      ),
      maxBitrate:
        baseline[idx].maxBitrate === undefined
          ? idx === 0
            ? profile.maxBitrate
            : undefined
          : Math.round(baseline[idx].maxBitrate * factor),
    }))
  }

  if (layout === 'single') {
    const [encoding] = current
    const [pristine] = baseline
    return [
      {
        ...encoding,
        scaleResolutionDownBy: scaleFor(
          pristine.scaleResolutionDownBy,
          profile,
          context
        ),
        maxFramerate: minDefined(pristine.maxFramerate, profile.maxFramerate),
        maxBitrate: minDefined(pristine.maxBitrate, profile.maxBitrate),
      },
    ]
  }

  // Simulcast: one small layer does the whole job, the others are parked.
  return current.map((encoding, idx) => {
    if (idx > 0) {
      return {
        ...encoding,
        active: false,
        ...(context.isFirefox ? FIREFOX_PARKED_LAYER : {}),
      }
    }
    // Nobody is watching: dynacast paused it, and on Firefox starved it too.
    // Leave it that way, the next pass caps it once someone watches again.
    if (encoding.active === false) return encoding
    return {
      ...encoding,
      // It was the smallest layer and is now the only one: size it for the
      // profile, and give it the budget of the largest one. Without a size to
      // compute from, it stays as small as it was.
      scaleResolutionDownBy:
        profile.maxHeight && context.captureShortSide
          ? scaleFor(1, profile, context)
          : baseline[0].scaleResolutionDownBy,
      maxFramerate: minDefined(
        maxDefined(baseline.map((b) => b.maxFramerate)),
        profile.maxFramerate
      ),
      maxBitrate: minDefined(
        maxDefined(baseline.map((b) => b.maxBitrate)),
        profile.maxBitrate
      ),
    }
  })
}

/**
 * The encodings a sender should go back to once no mode is on.
 *
 * A parked layer gets back the `active` dynacast last gave it. We cannot see
 * dynacast turn off a layer that we already turned off, but it never keeps a
 * layer on above one it paused: with the smallest layer paused, nobody is
 * watching, and the parked layers stay as they are.
 */
export const restoreEncodings = (
  current: Encoding[],
  baseline: ManagedEncoding[]
): Encoding[] => {
  const isSimulcast = detectLayout(current) === 'simulcast'
  const isPaused = current[0]?.active === false
  return current.map((encoding, idx) => {
    const { active, ...pristine } = baseline[idx]
    if (!isSimulcast || idx === 0) return { ...encoding, ...pristine }
    if (isPaused) return encoding
    return { ...encoding, ...pristine, active }
  })
}
