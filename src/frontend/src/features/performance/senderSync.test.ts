import type { LocalVideoTrack } from 'livekit-client'
import { describe, expect, it, vi } from 'vitest'
import type { Encoding } from './encodings'
import type { PublishProfile } from './profiles'
import { syncCameraEncodings } from './senderSync'

vi.mock('@/utils/livekit', () => ({ isFireFox: () => false }))

const CPU: PublishProfile = {
  maxHeight: 360,
  maxFramerate: 15,
  maxBitrate: 300_000,
}

const svc = (): Encoding[] => [
  {
    active: true,
    maxBitrate: 1_445_000,
    maxFramerate: 30,
    scalabilityMode: 'L3T3_KEY',
  },
]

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

/** A sender that keeps its parameters, as far as these tests are concerned. */
const createSender = (initial: Encoding[], state = 'connected') => {
  let encodings = structuredClone(initial)
  const sender = {
    transport: { state },
    getParameters: vi.fn(() => ({ encodings: structuredClone(encodings) })),
    setParameters: vi.fn(async (params: { encodings: Encoding[] }) => {
      encodings = structuredClone(params.encodings)
    }),
  }
  return {
    sender: sender as unknown as RTCRtpSender,
    setParameters: sender.setParameters,
    read: () => structuredClone(encodings),
    /** Someone else, dynacast or livekit-client, writes to the sender. */
    write: (next: Encoding[]) => {
      encodings = structuredClone(next)
    },
  }
}

const createTrack = (
  sender?: RTCRtpSender,
  backupSenders: Array<RTCRtpSender | undefined> = []
) =>
  ({
    sender,
    simulcastCodecs: new Map(
      backupSenders.map((backup, idx) => [`codec-${idx}`, { sender: backup }])
    ),
    dimensions: { width: 1280, height: 720 },
  }) as unknown as LocalVideoTrack

describe('syncCameraEncodings', () => {
  it('caps the sender, then restores it', async () => {
    const main = createSender(svc())
    const track = createTrack(main.sender)

    await syncCameraEncodings(track, CPU)
    expect(main.read()[0]).toMatchObject({
      scaleResolutionDownBy: 2,
      maxFramerate: 15,
      maxBitrate: 300_000,
    })

    await syncCameraEncodings(track, null)
    expect(main.read()[0]).toMatchObject({
      maxFramerate: 30,
      maxBitrate: 1_445_000,
    })
    expect(main.read()[0].scaleResolutionDownBy).toBeUndefined()
  })

  it('writes only when the sender differs from what it should be', async () => {
    const main = createSender(svc())
    const track = createTrack(main.sender)

    await syncCameraEncodings(track, CPU)
    await syncCameraEncodings(track, CPU)
    await syncCameraEncodings(track, CPU, { isPeriodic: true })
    expect(main.setParameters).toHaveBeenCalledTimes(1)

    await syncCameraEncodings(track, null)
    await syncCameraEncodings(track, null)
    expect(main.setParameters).toHaveBeenCalledTimes(2)
  })

  it('leaves alone a sender it never capped', async () => {
    const main = createSender(svc())

    await syncCameraEncodings(createTrack(main.sender), null)

    expect(main.setParameters).not.toHaveBeenCalled()
  })

  it('caps the senders of the backup codecs too', async () => {
    const main = createSender(svc())
    const backup = createSender(simulcast())
    const closed = createSender(simulcast(), 'closed')
    const track = createTrack(main.sender, [
      backup.sender,
      closed.sender,
      undefined,
    ])

    await syncCameraEncodings(track, CPU)

    expect(backup.read().map((e) => e.active)).toEqual([true, false, false])
    expect(closed.setParameters).not.toHaveBeenCalled()

    await syncCameraEncodings(track, null)
    expect(backup.read()).toEqual(simulcast())
  })

  it('does nothing without a sender, before the camera is published', async () => {
    await expect(
      syncCameraEncodings(createTrack(undefined), CPU)
    ).resolves.toBeUndefined()
  })

  it('ends restored when a restore is asked while a cap is being written', async () => {
    const main = createSender(svc())
    const track = createTrack(main.sender)

    // Not awaited: the settings toggled on and off in a row
    const capping = syncCameraEncodings(track, CPU)
    const restoring = syncCameraEncodings(track, null)
    await Promise.all([capping, restoring])

    expect(main.setParameters).toHaveBeenCalledTimes(2)
    expect(main.read()[0]).toMatchObject({
      maxFramerate: 30,
      maxBitrate: 1_445_000,
    })
  })

  it('keeps what to restore when restoring fails', async () => {
    const main = createSender(svc())
    const track = createTrack(main.sender)
    await syncCameraEncodings(track, CPU)

    const error = new Error('InvalidStateError')
    main.setParameters.mockRejectedValueOnce(error)
    await expect(syncCameraEncodings(track, null)).rejects.toBe(error)
    expect(main.read()[0].maxFramerate).toBe(15)

    await syncCameraEncodings(track, null)
    expect(main.read()[0]).toMatchObject({
      maxFramerate: 30,
      maxBitrate: 1_445_000,
    })
  })

  it('still caps the other senders when one fails', async () => {
    const main = createSender(svc())
    const backup = createSender(simulcast())
    const error = new Error('InvalidModificationError')
    main.setParameters.mockRejectedValueOnce(error)

    await expect(
      syncCameraEncodings(createTrack(main.sender, [backup.sender]), CPU)
    ).rejects.toBe(error)

    expect(backup.read().map((e) => e.active)).toEqual([true, false, false])
  })

  it('puts the caps back after dynacast turned the parked layers on', async () => {
    const main = createSender(simulcast())
    const track = createTrack(main.sender)
    await syncCameraEncodings(track, CPU)

    main.write(main.read().map((e) => ({ ...e, active: true })))
    await syncCameraEncodings(track, CPU, { isPeriodic: true })

    expect(main.read().map((e) => e.active)).toEqual([true, false, false])
  })

  it('restores to the encodings livekit-client computed in the meantime', async () => {
    const main = createSender(svc())
    const track = createTrack(main.sender)
    await syncCameraEncodings(track, CPU)

    // The camera restarted with another size
    main.write([{ ...svc()[0], maxBitrate: 2_550_000 }])
    await syncCameraEncodings(track, CPU, { isPeriodic: true })
    expect(main.read()[0].maxBitrate).toBe(300_000)

    await syncCameraEncodings(track, null)
    expect(main.read()[0]).toMatchObject({
      maxBitrate: 2_550_000,
      maxFramerate: 30,
    })
  })

  it('backs off when every periodic pass has to write again', async () => {
    const main = createSender(simulcast())
    const track = createTrack(main.sender)
    await syncCameraEncodings(track, CPU)
    main.setParameters.mockClear()

    const writes: number[] = []
    for (let pass = 1; pass <= 16; pass += 1) {
      // Something keeps undoing us
      main.write(simulcast())
      await syncCameraEncodings(track, CPU, { isPeriodic: true })
      if (main.setParameters.mock.calls.length > writes.length) {
        writes.push(pass)
      }
    }

    expect(writes).toEqual([1, 2, 4, 8, 16])
  })

  it('looks again at once when asked outside of the periodic passes', async () => {
    const main = createSender(simulcast())
    const track = createTrack(main.sender)
    await syncCameraEncodings(track, CPU)
    for (let pass = 1; pass <= 4; pass += 1) {
      main.write(simulcast())
      await syncCameraEncodings(track, CPU, { isPeriodic: true })
    }
    main.setParameters.mockClear()

    main.write(simulcast())
    await syncCameraEncodings(track, CPU)

    expect(main.setParameters).toHaveBeenCalledTimes(1)
  })
})
