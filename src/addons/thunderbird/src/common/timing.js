// The clock the waiting loops run on, which tests swap for their own.
const defaultTiming = {
  now: () => Date.now(),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
};

module.exports = { defaultTiming };
