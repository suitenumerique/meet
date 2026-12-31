import { LimitReachedAlertDialog } from './LimitReachedAlertDialog'
import { ErrorAlertDialog } from './ErrorAlertDialog'

export const RecordingProvider = () => {
  return (
    <>
      <LimitReachedAlertDialog />
      <ErrorAlertDialog />
    </>
  )
}
