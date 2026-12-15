import { beforeEach, describe, expect, it } from 'vitest'
import {
  disablePerformanceMode,
  enablePerformanceMode,
  performanceModeStore,
  resetPerformanceModes,
} from './performanceMode'

describe('performanceModeStore', () => {
  beforeEach(() => {
    resetPerformanceModes()
  })

  it('turns each mode on and off on its own', () => {
    enablePerformanceMode('cpu', 'manual')
    enablePerformanceMode('connection', 'suggestion')
    disablePerformanceMode('cpu')

    expect(performanceModeStore.cpu).toEqual({ enabled: false, trigger: null })
    expect(performanceModeStore.connection).toEqual({
      enabled: true,
      trigger: 'suggestion',
    })
  })

  it('remembers what first turned a mode on', () => {
    enablePerformanceMode('cpu', 'auto')
    enablePerformanceMode('cpu', 'manual')

    expect(performanceModeStore.cpu.trigger).toBe('auto')
  })

  it('reads turning off an automatic low CPU mode as a refusal', () => {
    enablePerformanceMode('cpu', 'auto')
    disablePerformanceMode('cpu')

    expect(performanceModeStore.isCpuAutoDeclined).toBe(true)
  })

  it('does not read turning off a mode the user chose as a refusal', () => {
    enablePerformanceMode('cpu', 'manual')
    disablePerformanceMode('cpu')
    disablePerformanceMode('cpu')

    expect(performanceModeStore.isCpuAutoDeclined).toBe(false)
  })

  it('forgets everything when reset, refusals and suggestions included', () => {
    enablePerformanceMode('cpu', 'auto')
    disablePerformanceMode('cpu')
    enablePerformanceMode('connection', 'manual')
    performanceModeStore.isLowConnectionSuggested = true
    performanceModeStore.isRestoreSuggested = true

    resetPerformanceModes()

    expect(performanceModeStore).toEqual({
      cpu: { enabled: false, trigger: null },
      connection: { enabled: false, trigger: null },
      isCpuAutoDeclined: false,
      isLowConnectionSuggested: false,
      isRestoreSuggested: false,
    })
  })
})
