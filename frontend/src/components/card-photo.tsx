import { useEffect, useRef, useState } from "react"

// After at least 1, 2, 4, 8, 16 and 32 seconds. Together longer than the minute for which the backend counts requests.
const RETRIES = 6

type CardPhotoProps = { src: string; className: string }

/**
 * A photo on a card of a public page. Whoever moves quickly through many cards asks for more photos at once than
 * the server allows, so a refused one is tried again while it is near the visible area.
 */
export default function CardPhoto(props: CardPhotoProps) {
  return <RetriedPhoto key={props.src} {...props} />
}

function RetriedPhoto({ src, className }: CardPhotoProps) {
  const image = useRef<HTMLImageElement>(null)
  const [retry, setRetry] = useState(0)
  const [failed, setFailed] = useState(false)

  // The browser doesn't tell why a photo failed, so a missing one is tried again too, but not forever.
  useEffect(() => {
    if (!failed || retry >= RETRIES || !image.current) return
    let timer: number | undefined
    const observer = new IntersectionObserver((entries) => {
      window.clearTimeout(timer)
      if (!entries.at(-1)?.isIntersecting) return
      // Spread out, so that the photos aren't all refused together again.
      timer = window.setTimeout(() => { setFailed(false); setRetry(retry + 1) }, 1000 * 2 ** retry * (1 + Math.random() / 2))
    }, { rootMargin: "400px" })
    observer.observe(image.current)
    return () => { observer.disconnect(); window.clearTimeout(timer) }
  }, [failed, retry])

  // Only a new element asks for the same address again.
  return <img key={retry} ref={image} src={src} alt="" loading="lazy" className={className} onError={() => setFailed(true)} />
}
