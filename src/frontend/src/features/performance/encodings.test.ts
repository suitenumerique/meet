import { describe, expect, it } from 'vitest'
import {
  capEncodings,
  detectLayout,
  pickManaged,
  restoreEncodings,
  updateBaseline,
  type CaptureContext,
  type Encoding,
} from './encodings'
import type { PublishProfile } from './profiles'

const CPU: PublishProfile = {
  maxHeight: 360,
  maxFramerate: 15,
  maxBitrate: 300_000,
}
const CONNECTION: PublishProfile = { maxHeight: 180, maxBitrate: 160_000 }

const HD: CaptureContext = { captureShortSide: 720, isFirefox: false }

/** VP9 on Chromium: one encoding carrying the three SVC layers. */
const svc = (): Encoding[] => [
  {
    active: true,
    maxBitrate: 1_445_000,
    maxFramerate: 30,
    scalabilityMode: 'L3T3_KEY',
  },
]

/** VP8 or H264: one encoding per layer, smallest first. */
const simulcast = (): Encoding[] => [
  {
    rid: 'q',
    active: true,
    scaleResolutionDownBy: 4,
    maxBitrate: 160_000,
    maxFramerate: 20,
  },
  {
    rid: 'h',
    active: true,
    scaleResolutionDownBy: 2,
    maxBitrate: 450_000,
    maxFramerate: 20,
  },
  {
    rid: 'f',
    active: true,
    scaleResolutionDownBy: 1,
    maxBitrate: 1_700_000,
    maxFramerate: 30,
  },
]

/** VP9 on Safari: one encoding per SVC layer, largest first. */
const legacySvc = (): Encoding[] => [
  {
    rid: 'f',
    active: true,
    scaleResolutionDownBy: 1,
    maxBitrate: 1_445_000,
    maxFramerate: 30,
    scalabilityMode: 'L3T3_KEY',
  },
  {
    rid: 'h',
    active: true,
    scaleResolutionDownBy: 2,
    maxBitrate: 481_667,
    maxFramerate: 30,
  },
  {
    rid: 'q',
    active: true,
    scaleResolutionDownBy: 4,
    maxBitrate: 160_556,
    maxFramerate: 30,
  },
]

const cap = (encodings: Encoding[], profile = CPU, context = HD) =>
  capEncodings(encodings, encodings.map(pickManaged), profile, context)

describe('detectLayout', () => {
  it('tells the three layouts livekit-client publishes apart', () => {
    expect(detectLayout(svc())).toBe('single')
    expect(detectLayout(simulcast())).toBe('simulcast')
    expect(detectLayout(legacySvc())).toBe('legacySvc')
  })

  it('reads VP9 simulcast, a mode on every encoding, as simulcast', () => {
    const encodings = simulcast().map((e) => ({
      ...e,
      scalabilityMode: 'L1T3',
    }))
    expect(detectLayout(encodings)).toBe('simulcast')
  })

  it('does not need the browser to hand `scalabilityMode` back', () => {
    const encodings = legacySvc().map((e) => ({
      ...e,
      scalabilityMode: undefined,
    }))
    expect(detectLayout(encodings)).toBe('legacySvc')
  })

  it('is cautious with several encodings it does not know the order of', () => {
    const encodings: Encoding[] = [{ maxBitrate: 1 }, { maxBitrate: 2 }]
    expect(detectLayout(encodings)).toBe('legacySvc')
  })
})

describe('capEncodings', () => {
  describe('on a single encoding', () => {
    it('brings the picture down to the profile and keeps the SVC layers', () => {
      expect(cap(svc())).toEqual([
        {
          active: true,
          scaleResolutionDownBy: 2,
          maxFramerate: 15,
          maxBitrate: 300_000,
          scalabilityMode: 'L3T3_KEY',
        },
      ])
    })

    it('follows the size of the capture, on its short side', () => {
      const scaleOf = (captureShortSide?: number) =>
        cap(svc(), CPU, { captureShortSide, isFirefox: false })[0]
          .scaleResolutionDownBy

      expect(scaleOf(1080)).toBe(3)
      expect(scaleOf(480)).toBe(1.33)
      // Already small enough, or not known yet: no scale is written
      expect(scaleOf(360)).toBeUndefined()
      expect(scaleOf(undefined)).toBeUndefined()
    })

    it('never raises what was already below the profile', () => {
      const small: Encoding[] = [
        { scaleResolutionDownBy: 4, maxFramerate: 10, maxBitrate: 100_000 },
      ]
      expect(cap(small)).toEqual(small)
    })

    it('leaves alone the axes the profile does not cap', () => {
      const [encoding] = cap(svc(), CONNECTION)
      expect(encoding).toMatchObject({
        scaleResolutionDownBy: 4,
        maxFramerate: 30,
        maxBitrate: 160_000,
      })
    })
  })

  describe('on simulcast', () => {
    it('keeps the smallest layer for the whole stream and parks the others', () => {
      expect(cap(simulcast())).toEqual([
        {
          rid: 'q',
          active: true,
          scaleResolutionDownBy: 2,
          maxBitrate: 300_000,
          maxFramerate: 15,
        },
        {
          rid: 'h',
          active: false,
          scaleResolutionDownBy: 2,
          maxBitrate: 450_000,
          maxFramerate: 20,
        },
        {
          rid: 'f',
          active: false,
          scaleResolutionDownBy: 1,
          maxBitrate: 1_700_000,
          maxFramerate: 30,
        },
      ])
    })

    it('starves the parked layers on Firefox, which ignores `active`', () => {
      const [, medium, high] = cap(simulcast(), CPU, { ...HD, isFirefox: true })
      // What livekit-client writes when dynacast turns a layer off, and
      // resets when it turns it back on: nothing more
      const starved = {
        active: false,
        scaleResolutionDownBy: 4,
        maxBitrate: 10,
        maxFrameRate: 2,
      }
      expect(medium).toEqual({ rid: 'h', maxFramerate: 20, ...starved })
      expect(high).toEqual({ rid: 'f', maxFramerate: 30, ...starved })
    })

    it('does not wake up a layer dynacast paused', () => {
      const paused = simulcast().map((e) => ({ ...e, active: false }))
      expect(cap(paused)).toEqual(paused)
    })

    it('keeps the smallest layer small until the capture size is known', () => {
      const [low] = cap(simulcast(), CPU, { isFirefox: false })
      expect(low.scaleResolutionDownBy).toBe(4)
    })
  })

  describe('on legacy SVC', () => {
    it('lowers the bitrate and the framerate, and never touches the scale', () => {
      expect(cap(legacySvc())).toEqual([
        {
          rid: 'f',
          active: true,
          scaleResolutionDownBy: 1,
          maxBitrate: 300_000,
          maxFramerate: 15,
          scalabilityMode: 'L3T3_KEY',
        },
        {
          rid: 'h',
          active: true,
          scaleResolutionDownBy: 2,
          maxBitrate: 100_000,
          maxFramerate: 15,
        },
        {
          rid: 'q',
          active: true,
          scaleResolutionDownBy: 4,
          maxBitrate: 33_333,
          maxFramerate: 15,
        },
      ])
    })
  })

  it('gives the same answer when applied twice', () => {
    for (const encodings of [svc(), simulcast(), legacySvc()]) {
      const baseline = encodings.map(pickManaged)
      const once = capEncodings(encodings, baseline, CPU, HD)
      expect(capEncodings(once, baseline, CPU, HD)).toEqual(once)
    }
  })

  it('loosens with the profile, since it starts from the baseline', () => {
    const encodings = svc()
    const baseline = encodings.map(pickManaged)
    const strict = capEncodings(encodings, baseline, CONNECTION, HD)
    expect(capEncodings(strict, baseline, CPU, HD)).toEqual(cap(svc()))
  })
})

describe('restoreEncodings', () => {
  it('gives back what capping changed, on every layout', () => {
    for (const make of [svc, simulcast, legacySvc]) {
      const baseline = make().map(pickManaged)
      for (const isFirefox of [false, true]) {
        const capped = capEncodings(make(), baseline, CPU, { ...HD, isFirefox })
        expect(restoreEncodings(capped, baseline).map(pickManaged)).toEqual(
          baseline
        )
      }
    }
  })

  it('leaves the parked layers off while nobody is watching', () => {
    const baseline = simulcast().map(pickManaged)
    for (const isFirefox of [false, true]) {
      const capped = capEncodings(simulcast(), baseline, CPU, {
        ...HD,
        isFirefox,
      })
      // Dynacast pauses the only layer left: it cannot tell us about the others
      const paused = capped.map((e, idx) =>
        idx === 0 ? { ...e, active: false } : e
      )

      const restored = restoreEncodings(paused, baseline)

      expect(restored.map((e) => e.active)).toEqual([false, false, false])
      // On Firefox they stay starved too, until dynacast turns them back on
      expect(restored.slice(1)).toEqual(paused.slice(1))
      expect(pickManaged(restored[0])).toEqual({
        ...baseline[0],
        active: false,
      })
    }
  })

  it('leaves `active` to dynacast on the layers we did not park', () => {
    const baseline = svc().map(pickManaged)
    const paused = cap(svc()).map((e) => ({ ...e, active: false }))
    expect(restoreEncodings(paused, baseline)[0].active).toBe(false)
  })
})

describe('updateBaseline', () => {
  it('starts from the sender as it is', () => {
    expect(updateBaseline(undefined, undefined, simulcast())).toEqual(
      simulcast().map(pickManaged)
    )
  })

  it('keeps the baseline while the sender holds what we wrote', () => {
    const baseline = simulcast().map(pickManaged)
    const capped = cap(simulcast())
    expect(updateBaseline(baseline, capped.map(pickManaged), capped)).toEqual(
      baseline
    )
  })

  it('tolerates a scale handed back with fewer digits', () => {
    const baseline = svc().map(pickManaged)
    const applied = [{ ...baseline[0], scaleResolutionDownBy: 1.33 }]
    const current = [{ ...svc()[0], scaleResolutionDownBy: 1.3333333 }]
    expect(updateBaseline(baseline, applied, current)).toEqual(baseline)
  })

  it('adopts the encodings livekit-client computed for a new capture size', () => {
    const baseline = svc().map(pickManaged)
    const applied = cap(svc()).map(pickManaged)
    // Another camera: the caps are gone, and the bitrate is the one of 1080p
    const recomputed: Encoding[] = [
      { ...svc()[0], maxBitrate: 2_550_000, maxFramerate: 30 },
    ]

    const next = updateBaseline(baseline, applied, recomputed)

    expect(next[0]).toMatchObject({ maxBitrate: 2_550_000, maxFramerate: 30 })
    expect(next[0].scaleResolutionDownBy).toBeUndefined()
  })

  it('remembers that dynacast wants a parked layer back', () => {
    const paused = simulcast().map((e, idx) => ({ ...e, active: idx === 0 }))
    const baseline = paused.map(pickManaged)
    const capped = capEncodings(paused, baseline, CPU, HD)
    // Someone starts watching in high quality: dynacast turns the layers on
    const turnedBackOn = capped.map((e) => ({ ...e, active: true }))

    const next = updateBaseline(baseline, capped.map(pickManaged), turnedBackOn)

    expect(next.map((b) => b.active)).toEqual([true, true, true])
    expect(
      restoreEncodings(capEncodings(turnedBackOn, next, CPU, HD), next).map(
        (e) => e.active
      )
    ).toEqual([true, true, true])
  })

  it('takes over the values Firefox dynacast resets a layer to', () => {
    const firefox = { ...HD, isFirefox: true }
    // Nobody was watching when the mode came on: every layer is starved
    const starved: Encoding[] = simulcast().map((e) => ({
      ...e,
      active: false,
      scaleResolutionDownBy: 4,
      maxBitrate: 10,
      maxFrameRate: 2,
    }))
    const baseline = starved.map(pickManaged)
    const capped = capEncodings(starved, baseline, CPU, firefox)
    expect(capped[0]).toEqual(starved[0])

    // Someone watches: dynacast gives every layer its original values back
    const turnedBackOn = simulcast()
    const next = updateBaseline(baseline, capped.map(pickManaged), turnedBackOn)
    expect(next).toEqual(simulcast().map(pickManaged))

    const [low, medium] = capEncodings(turnedBackOn, next, CPU, firefox)
    expect(low).toMatchObject({
      active: true,
      scaleResolutionDownBy: 2,
      maxBitrate: 300_000,
    })
    expect(medium).toMatchObject({ active: false, maxBitrate: 10 })
  })
})
