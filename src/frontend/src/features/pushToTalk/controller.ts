export type PushToTalkSource = 'keyboard' | 'pointer'

export type PushToTalkEngineOptions = {
  setMicEnabled: (enabled: boolean) => Promise<void> | void
  onTalkingChange: (isTalking: boolean) => void
  getReleaseDelayMs: () => number
  canActivate?: () => boolean
}

export type PushToTalkEngine = {
  press: (source: PushToTalkSource) => void
  release: (source: PushToTalkSource, options?: { immediate?: boolean }) => void
  forceRelease: () => void
  isSourceActive: (source: PushToTalkSource) => boolean
  isTalking: () => boolean
  dispose: () => void
}

export function createPushToTalkEngine({
  setMicEnabled,
  onTalkingChange,
  getReleaseDelayMs,
  canActivate = () => true,
}: PushToTalkEngineOptions): PushToTalkEngine {
  const activeSources = new Set<PushToTalkSource>()
  let desiredTalking = false
  let appliedTalking = false
  let isSyncing = false
  let releaseTimer: ReturnType<typeof setTimeout> | null = null

  const clearReleaseTimer = () => {
    if (releaseTimer !== null) {
      clearTimeout(releaseTimer)
      releaseTimer = null
    }
  }

  const syncMicState = async () => {
    if (isSyncing) return
    isSyncing = true
    try {
      while (appliedTalking !== desiredTalking) {
        const target = desiredTalking
        appliedTalking = target
        try {
          await setMicEnabled(target)
        } catch {
          if (target) {
            clearReleaseTimer()
            activeSources.clear()
            desiredTalking = false
            appliedTalking = false
            onTalkingChange(false)
          }
          break
        }
      }
    } finally {
      isSyncing = false
    }
  }

  const setTalking = (next: boolean) => {
    if (desiredTalking === next) return
    desiredTalking = next
    onTalkingChange(next)
    void syncMicState()
  }

  const press = (source: PushToTalkSource) => {
    if (!canActivate()) return
    clearReleaseTimer()
    activeSources.add(source)
    setTalking(true)
  }

  const release = (
    source: PushToTalkSource,
    options?: { immediate?: boolean }
  ) => {
    if (!activeSources.has(source)) return
    activeSources.delete(source)

    if (activeSources.size > 0) return

    clearReleaseTimer()

    const delayMs = options?.immediate ? 0 : Math.max(0, getReleaseDelayMs())
    if (delayMs === 0) {
      setTalking(false)
      return
    }

    releaseTimer = setTimeout(() => {
      releaseTimer = null
      if (activeSources.size === 0) {
        setTalking(false)
      }
    }, delayMs)
  }

  const forceRelease = () => {
    clearReleaseTimer()
    activeSources.clear()
    setTalking(false)
  }

  const dispose = () => {
    clearReleaseTimer()
    activeSources.clear()
    if (desiredTalking) {
      desiredTalking = false
      onTalkingChange(false)
      void syncMicState()
    }
  }

  return {
    press,
    release,
    forceRelease,
    isSourceActive: (source) => activeSources.has(source),
    isTalking: () => desiredTalking,
    dispose,
  }
}

type PointerActions = {
  start: () => void
  stop: (immediate?: boolean) => void
}

let activePointerActions: PointerActions | null = null

export const registerPushToTalkPointerActions = (
  actions: PointerActions | null
) => {
  activePointerActions = actions
}

export const startPushToTalkPointer = () => {
  activePointerActions?.start()
}

export const stopPushToTalkPointer = (immediate = false) => {
  activePointerActions?.stop(immediate)
}
