import { proxy, ref } from 'valtio'
import type { LiveKitAnnotationsTransport } from '@/features/annotations/livekitAnnotationsTransport'

type RefBox<T extends object> = ReturnType<typeof ref<T>>

type AnnotationsState = {
  transport: RefBox<LiveKitAnnotationsTransport> | null
  canAnnotate: boolean
  activeTrackSid: string | null
}

export const annotationsStore = proxy<AnnotationsState>({
  transport: null,
  canAnnotate: true,
  activeTrackSid: null,
})

export const initAnnotationsSession = (
  transport: LiveKitAnnotationsTransport,
  canAnnotate: boolean
): void => {
  annotationsStore.transport = ref(transport)
  annotationsStore.canAnnotate = canAnnotate
  annotationsStore.activeTrackSid = null
}

export const resetAnnotationsStore = (): void => {
  annotationsStore.transport = null
  annotationsStore.canAnnotate = true
  annotationsStore.activeTrackSid = null
}

export const toggleAnnotationMode = (trackSid: string): void => {
  if (!annotationsStore.canAnnotate) {
    annotationsStore.activeTrackSid = null
    return
  }
  annotationsStore.activeTrackSid =
    annotationsStore.activeTrackSid === trackSid ? null : trackSid
}

export const stopAnnotationMode = (trackSid?: string): void => {
  if (!trackSid || annotationsStore.activeTrackSid === trackSid) {
    annotationsStore.activeTrackSid = null
  }
}
