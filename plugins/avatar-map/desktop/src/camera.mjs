// Your camera on the call: only ever this element. No recorder, no canvas, no upload, no file. A stream that
// arrives after the view is gone is stopped at once, so cleanup can never leave the camera light on.

export function attachCamera(mediaDevices, getElement, onError) {
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== 'function') {
    onError('this window has no camera access (navigator.mediaDevices is missing)')
    return () => {}
  }
  let stream = null
  let cancelled = false
  const stop = got => got && got.getTracks().forEach(track => track.stop())
  mediaDevices.getUserMedia({ video: true, audio: false }).then(got => {
    if (cancelled) {
      stop(got)
      return
    }
    stream = got
    const element = getElement()
    if (element) {
      element.srcObject = got
      Promise.resolve(element.play && element.play()).catch(error => {
        if (!cancelled) {
          onError(`the camera preview would not start: ${String(error && error.message || error)}`)
        }
      })
    }
  }).catch(error => {
    if (!cancelled) {
      onError(String(error && error.message || error))
    }
  })
  return () => {
    cancelled = true
    stop(stream)
    stream = null
  }
}
