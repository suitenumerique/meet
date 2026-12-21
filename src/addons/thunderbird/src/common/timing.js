// The clock the waiting code runs on, which tests swap for their own.
const defaultTiming = {
  now: () => Date.now(),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
};

/**
 * Calls `attempt` again and again, `intervalMs` apart, until it resolves with
 * anything but undefined, and resolves with that. After `timeoutMs` it gives
 * up and resolves with undefined. An attempt that throws ends the wait.
 */
function repeatUntil(
  attempt,
  { intervalMs, timeoutMs },
  timing = defaultTiming,
) {
  const deadline = timing.now() + timeoutMs;
  const next = async () => {
    if (timing.now() >= deadline) {
      return undefined;
    }
    const result = await attempt();
    if (result !== undefined) {
      return result;
    }
    await timing.sleep(intervalMs);
    return next();
  };
  return next();
}

module.exports = { defaultTiming, repeatUntil };
