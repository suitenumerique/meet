import type { Track, TrackProcessor, ProcessorOptions } from 'livekit-client'
import type { WasmProcessorNode } from '@libreaudio/la-call'

// Use Jitsi's approach: maintain a global AudioContext variable
// and suspend/resume it as needed to manage audio state
let audioContext: AudioContext

// Voice isolation strength, 0-100 %.
const NOISE_REDUCTION_INTENSITY = 95

type LaCallModule = typeof import('@libreaudio/la-call')

let laCallModulePromise: Promise<LaCallModule> | undefined

/**
 * Lazily import '@libreaudio/la-call'.
 *
 * The module itself is small: since 0.2 the wasm and the worklet are separate
 * assets, fetched by the library on first use. The import is still deferred
 * so the call page does not load it until noise reduction is needed, and the
 * promise is cached so repeated init() calls reuse the same module.
 */
function loadLaCall(): Promise<LaCallModule> {
  if (!laCallModulePromise) {
    laCallModulePromise = import('@libreaudio/la-call')
    // Allow a later call to retry after a failed import (e.g. network error).
    laCallModulePromise.catch(() => {
      laCallModulePromise = undefined
    })
  }
  return laCallModulePromise
}

export interface AudioProcessorInterface extends TrackProcessor<Track.Kind.Audio> {
  name: string
}

export class RnnNoiseProcessor implements AudioProcessorInterface {
  name: string = 'noise-reduction'
  processedTrack?: MediaStreamTrack

  private source?: MediaStreamTrack
  private sourceNode?: MediaStreamAudioSourceNode
  private destinationNode?: MediaStreamAudioDestinationNode
  private noiseSuppressionNode?: WasmProcessorNode

  async init(opts: ProcessorOptions<Track.Kind.Audio>) {
    if (!opts.track) {
      throw new Error('Track is required for audio processing')
    }

    this.source = opts.track as MediaStreamTrack

    // The default sample rate is kept on purpose: la-call resamples to 48 kHz
    // internally, and forcing a context rate that differs from the mic's makes
    // createMediaStreamSource() throw in Firefox.
    if (!audioContext) {
      audioContext = new AudioContext()
    } else {
      await audioContext.resume()
    }

    this.sourceNode = audioContext.createMediaStreamSource(
      new MediaStream([this.source])
    )

    // The node downmixes its input to mono itself, so stereo or mono capture
    // devices are both processed correctly (no left-channel-only output).
    const { createWasmProcessor } = await loadLaCall()
    this.noiseSuppressionNode = await createWasmProcessor(audioContext, {
      intensity: NOISE_REDUCTION_INTENSITY,
    })

    this.destinationNode = audioContext.createMediaStreamDestination()

    // Connect the audio processing chain
    this.sourceNode
      .connect(this.noiseSuppressionNode)
      .connect(this.destinationNode)

    // Get the processed track
    const tracks = this.destinationNode.stream.getAudioTracks()
    if (tracks.length === 0) {
      throw new Error('No audio tracks found for processing')
    }

    this.processedTrack = tracks[0]
  }

  async restart(opts: ProcessorOptions<Track.Kind.Audio>) {
    await this.destroy()
    return this.init(opts)
  }

  async destroy() {
    // Clean up audio nodes
    this.sourceNode?.disconnect()
    // destroy() disconnects the node and frees its wasm instance, which a
    // plain disconnect() would leave allocated in the worklet.
    this.noiseSuppressionNode?.destroy()
    this.destinationNode?.disconnect()

    /**
     * Audio Context Lifecycle Management
     *
     * We prefer suspending the audio context rather than destroying and recreating it
     * to avoid memory leaks in WebAssembly-based audio processing.
     *
     * Issue: When an AudioContext containing WebAssembly modules is destroyed,
     * the WASM resources are not properly garbage collected. This causes:
     * - Retained JavaScript VM instances
     * - Growing memory consumption over multiple create/destroy cycles
     * - Potential performance degradation
     *
     * Solution: Use suspend() and resume() methods instead of close() to maintain
     * the same context instance while controlling audio processing state.
     * It also lets la-call reuse the worklet module and the wasm it has
     * already compiled in this context.
     */
    await audioContext?.suspend()

    this.sourceNode = undefined
    this.destinationNode = undefined
    this.source = undefined
    this.processedTrack = undefined
    this.noiseSuppressionNode = undefined
  }
}
