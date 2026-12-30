// `joinedAt` is in whole seconds and takes a moment to arrive, so a small gap
// says nothing about the participant's clock.
const TOLERANCE_MS = 3000

/**
 * Milliseconds to add to this device's clock to match the server's, from the
 * time the server gave the participant's join, compared as soon as received.
 */
export const getClockOffset = (joinedAt: Date, now: number): number => {
  const offset = joinedAt.getTime() - now
  return Math.abs(offset) > TOLERANCE_MS ? offset : 0
}
