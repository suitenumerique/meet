import type { LocalVideoTrack } from 'livekit-client'
import { isFireFox } from '@/utils/livekit'
import {
  capEncodings,
  isSameManaged,
  pickManaged,
  restoreEncodings,
  updateBaseline,
  type Encoding,
  type ManagedEncoding,
} from './encodings'
import type { PublishProfile } from './profiles'

type SenderState = {
  /** What to go back to once no mode is on. */
  baseline: ManagedEncoding[]
  /** What we last left on the sender, to tell our writes from the others'. */
  applied: ManagedEncoding[]
  /** Periodic passes in a row that had to write again. */
  rewrites: number
  /** Periodic passes to sit out before looking again. */
  skips: number
}

/** Longest wait between two periodic passes on a sender, in passes. */
const MAX_SKIPS = 15

const states = new WeakMap<RTCRtpSender, SenderState>()
const queues = new WeakMap<RTCRtpSender, Promise<unknown>>()

/**
 * Runs the tasks of a sender one after the other. Reading its parameters,
 * working out new ones and writing them back spans an await: two of them
 * running at once, one applying and one restoring, would each write what the
 * other one just made stale.
 */
const enqueue = (sender: RTCRtpSender, task: () => Promise<void>) => {
  const run = (queues.get(sender) ?? Promise.resolve()).then(task)
  queues.set(
    sender,
    run.catch(() => undefined)
  )
  return run
}

/**
 * Every sender that carries the camera: the main one, and one per backup
 * codec, which livekit-client adds when someone cannot decode the main codec.
 */
const getSenders = (track: LocalVideoTrack) =>
  [
    track.sender,
    ...Array.from(track.simulcastCodecs.values(), (info) => info.sender),
  ].filter(
    (sender): sender is RTCRtpSender =>
      !!sender && sender.transport?.state !== 'closed'
  )

const isSame = (a: Encoding[], b: Encoding[]) =>
  a.every((encoding, idx) =>
    isSameManaged(pickManaged(encoding), pickManaged(b[idx]))
  )

const restoreSender = async (sender: RTCRtpSender) => {
  const state = states.get(sender)
  if (!state) return

  const params = sender.getParameters()
  const current: Encoding[] = params.encodings ?? []
  // The baseline no longer describes these encodings: they are not ours to fix.
  if (current.length > 0 && current.length === state.baseline.length) {
    const baseline = updateBaseline(state.baseline, state.applied, current)
    const restored = restoreEncodings(current, baseline)
    if (!isSame(restored, current)) {
      params.encodings = restored
      await sender.setParameters(params)
    }
  }
  // Only now: a write that failed must leave something to restore from.
  states.delete(sender)
}

const capSender = async (
  sender: RTCRtpSender,
  profile: PublishProfile,
  track: LocalVideoTrack,
  isPeriodic: boolean
) => {
  const state = states.get(sender)
  if (isPeriodic && state && state.skips > 0) {
    state.skips -= 1
    return
  }

  const params = sender.getParameters()
  const current: Encoding[] = params.encodings ?? []
  if (current.length === 0) return

  const { width, height } = track.dimensions ?? {}
  const baseline = updateBaseline(state?.baseline, state?.applied, current)
  const capped = capEncodings(current, baseline, profile, {
    captureShortSide: width && height ? Math.min(width, height) : undefined,
    isFirefox: isFireFox(),
  })

  const hasToWrite = !isSame(capped, current)
  if (hasToWrite) {
    params.encodings = capped
    await sender.setParameters(params)
  }

  // Dynacast and livekit-client write to the sender too, and nothing tells us
  // when: a periodic pass puts the caps back. Should a browser never keep what
  // we write, or the two of us keep undoing each other, each pass in a row
  // that has to write again waits twice as long as the one before.
  const rewrites = hasToWrite && isPeriodic ? (state?.rewrites ?? 0) + 1 : 0
  states.set(sender, {
    baseline,
    applied: capped.map(pickManaged),
    rewrites,
    skips: Math.min(2 ** Math.max(rewrites - 1, 0) - 1, MAX_SKIPS),
  })
}

/**
 * Brings the encodings of a camera track in line with `profile`, or back to
 * what they were when it is null.
 *
 * It works on the sender parameters rather than through livekit-client's
 * `prioritizePerformance()`, which cannot be undone: it disables dynacast and
 * the recomputing of the encodings for as long as the track lives.
 *
 * Safe to call again and again: it writes only when the sender differs from
 * what it should be. `isPeriodic` marks the calls made on a timer, which back
 * off when they keep finding something to write.
 */
export const syncCameraEncodings = async (
  track: LocalVideoTrack,
  profile: PublishProfile | null,
  { isPeriodic = false }: { isPeriodic?: boolean } = {}
) => {
  const results = await Promise.allSettled(
    getSenders(track).map((sender) =>
      enqueue(sender, () =>
        profile
          ? capSender(sender, profile, track, isPeriodic)
          : restoreSender(sender)
      )
    )
  )
  const failure = results.find((result) => result.status === 'rejected')
  if (failure) throw failure.reason
}
