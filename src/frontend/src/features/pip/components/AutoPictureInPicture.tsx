import { useAutoPictureInPicture } from '../hooks/useAutoPictureInPicture'

/**
 * Opens the picture-in-picture window automatically when the user switches
 * tabs or starts sharing their screen. Rendered as a null leaf component, so
 * that its state updates do not re-render the surrounding component tree.
 */
export const AutoPictureInPicture = () => {
  useAutoPictureInPicture()
  return null
}
