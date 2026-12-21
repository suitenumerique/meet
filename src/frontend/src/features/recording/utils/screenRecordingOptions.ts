import type { StartRecordingOptions } from '../api/startRecording'
import type { RecordingEncoding } from '../hooks/useRecordingEncoding'

/**
 * The options to start a screen recording with. A transcribed recording also
 * asks for the metadata collector, as a transcript recording does: the summary
 * service takes the participant names and speaker turns from its data.
 */
export const screenRecordingOptions = ({
  language,
  transcribe,
  collectMetadata,
  encoding,
}: {
  language?: string
  transcribe: boolean
  collectMetadata: boolean
  encoding?: RecordingEncoding
}): StartRecordingOptions => ({
  ...(language !== undefined && { language }),
  ...(transcribe && { transcribe: true, collect_metadata: collectMetadata }),
  ...(encoding && { encoding }),
})
