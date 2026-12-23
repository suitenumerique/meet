import { log, type TrackReferenceOrPlaceholder } from '@livekit/components-core'
import { Track } from 'livekit-client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { updateTilePages } from './updateTilePages'

type Tile = TrackReferenceOrPlaceholder

const placeholder = (identity: string) =>
  ({ participant: { identity }, source: Track.Source.Camera }) as Tile
const camera = (identity: string, trackSid = `TR_${identity}`) =>
  ({
    ...placeholder(identity),
    publication: { source: Track.Source.Camera, trackSid },
  }) as unknown as Tile

const ids = (tiles: Tile[]) =>
  tiles.map((t) =>
    'publication' in t && t.publication
      ? `${t.participant.identity}:${t.publication.trackSid}`
      : t.participant.identity
  )

describe('updateTilePages', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  // The first is the input behind "Element not part of the array:
  // b_camera_placeholder", which LiveKit threw before components-core 0.12.16.
  it.each([
    ['unpublished', placeholder('b')],
    ['republished', camera('b', 'TR_new')],
  ])('keeps the order when a camera is %s', (_, b) => {
    const error = vi.spyOn(log, 'error').mockImplementation(() => {})

    const tiles = updateTilePages(
      [camera('a'), camera('b')],
      [b, camera('a')],
      4
    )

    expect(error).not.toHaveBeenCalled()
    expect(tiles.map((t) => t.participant.identity)).toEqual(['a', 'b'])
    expect(tiles[1]).toBe(b)
  })

  // Switching the pin in the focus layout: the pinned tile leaves the
  // carousel and the one that was pinned comes back.
  it('gives the slot of a tile that left to the one that arrived', () => {
    const error = vi.spyOn(log, 'error').mockImplementation(() => {})
    const [me, a, b, c] = ['me', 'a', 'b', 'c'].map(placeholder)

    // The page has room to spare: nothing forces a swap.
    expect(ids(updateTilePages([me, b, c], [me, a, c], 4))).toEqual([
      'me',
      'a',
      'c',
    ])
    expect(error).not.toHaveBeenCalled()
  })

  it('puts the tiles that arrived at the end once the free slots are taken', () => {
    const [me, a, b, c, d] = ['me', 'a', 'b', 'c', 'd'].map(placeholder)

    expect(ids(updateTilePages([me, b, c], [me, a, c, d], 6))).toEqual([
      'me',
      'a',
      'c',
      'd',
    ])
  })

  it('keeps the order when two cameras of a participant are republished', () => {
    const error = vi.spyOn(log, 'error').mockImplementation(() => {})
    const [me, b] = ['me', 'b'].map(placeholder)

    const tiles = updateTilePages(
      [me, camera('a', 'TR_1'), camera('a', 'TR_2'), b],
      [me, camera('a', 'TR_3'), camera('a', 'TR_4'), b],
      6
    )

    expect(error).not.toHaveBeenCalled()
    expect(ids(tiles)).toEqual(['me', 'a:TR_3', 'a:TR_4', 'b'])
  })

  it('matches a camera by its track before its participant', () => {
    const me = placeholder('me')

    const tiles = updateTilePages(
      [me, camera('a', 'TR_1'), camera('a', 'TR_2')],
      [me, camera('a', 'TR_3'), camera('a', 'TR_1')],
      6
    )

    expect(ids(tiles)).toEqual(['me', 'a:TR_1', 'a:TR_3'])
  })

  // The step before `updatePages` leans on how that LiveKit function works
  // inside. Whatever an upgrade changes there, the result must hold the new
  // tiles, each of them once, and must not come from the error fallback.
  it('returns exactly the new tiles, whatever changed since the last render', () => {
    const error = vi.spyOn(log, 'error').mockImplementation(() => {})
    // Seeded, so that a failure can be replayed.
    let seed = 1
    const random = (below: number) => {
      seed = (seed * 1664525 + 1013904223) >>> 0
      return Math.floor((seed / 2 ** 32) * below)
    }
    // The cameras each participant publishes, by track sid.
    const room = new Map<string, string[]>()
    let published = 0
    const newSid = () => `TR_${published++}`
    let previous: Tile[] = []

    for (let render = 0; render < 2000; render++) {
      for (let changes = 1 + random(3); changes > 0; changes--) {
        const identity = `p${random(10)}`
        const sids = room.get(identity) ?? []
        switch (random(5)) {
          case 0: // leaves, or gets pinned
            room.delete(identity)
            break
          case 1: // joins, or unpublishes
            room.set(identity, [])
            break
          case 2: // publishes one more camera, two at most
            room.set(identity, [...sids, newSid()].slice(-2))
            break
          default: // publishes, or republishes what it had
            room.set(identity, (sids.length ? sids : ['']).map(newSid))
        }
      }
      const tiles = [...room].flatMap(([identity, sids]) =>
        sids.length
          ? sids.map((sid) => camera(identity, sid))
          : [placeholder(identity)]
      )
      // Any order will do as the sorted one.
      const sorted = tiles
        .map((tile) => ({ tile, at: random(1000) }))
        .sort((a, b) => a.at - b.at)
        .map(({ tile }) => tile)

      previous = updateTilePages(previous, sorted, 1 + random(6))

      expect(previous).toHaveLength(sorted.length)
      expect(sorted.filter((tile) => !previous.includes(tile))).toEqual([])
    }
    expect(error).not.toHaveBeenCalled()
  })
})
