import { useEffect, useEffectEvent, useRef, useState } from "react"
import { BarcodeDetector, prepareZXingModule } from "barcode-detector/ponyfill"
import zxingReaderWasm from "zxing-wasm/reader/zxing_reader.wasm?url"
import { Camera, LoaderCircle, RotateCcw, Zap } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { codesFromMiddle, createCodeFilter } from "@/utils/repeated-codes"

interface PrepareZXingOptions {
	overrides?: {
		locateFile?: (path: string, prefix: string) => string;
	};
}

prepareZXingModule({
	overrides: {
		locateFile: (path: string, prefix: string): string => {
			if (path.endsWith(".wasm")) {
				return zxingReaderWasm
			}
			return prefix + path
		},
	},
} as PrepareZXingOptions);

/** Whether the page can switch the light of the camera. The types of the DOM don't know "torch" yet. */
function hasLight(track: MediaStreamTrack): boolean {
	const { torch } = (track.getCapabilities?.() ?? {}) as { torch?: boolean | boolean[] }
	// The specification has a list of the possible values, browsers report a plain true.
	return Array.isArray(torch) ? torch.includes(true) && torch.includes(false) : torch === true
}

/** After this time without a picture, the scanner offers to start the camera again. */
const SLOW_START_MS = 8000

type ScannerProps = {
	onClose: () => void
	onCodeDetected: (barcode: string) => Promise<void>
	/**
	 * For scanning several things in a row: another code counts at once, the same one again after it was out of the
	 * picture for a moment. Without it, a code only counts after a picture without any.
	 */
	continuous?: boolean
	/** The page asks something about the last code. Nothing is read until onCodeDetected is done. */
	waiting?: boolean
}

export default function Scanner({ onClose, onCodeDetected, continuous = false, waiting = false }: ScannerProps) {
	const { t } = useTranslation()
	const videoRef = useRef<HTMLVideoElement>(null)
	const streamRef = useRef<MediaStream | null>(null)
	const frameRef = useRef<number | null>(null)
	const hasDetectedCodeRef = useRef(false)
	const [codeFilter] = useState(createCodeFilter)
	const [status, setStatus] = useState<"starting" | "scanning" | "looking-up" | "error">("starting")
	const [error, setError] = useState<string | null>(null)
	const [isSlow, setIsSlow] = useState(false)
	// Each new number starts the camera again.
	const [attempt, setAttempt] = useState(0)
	const [lightAvailable, setLightAvailable] = useState(false)
	// Kept here, because some versions of Safari report an old value in getSettings().
	const [lightOn, setLightOn] = useState(false)
	const [lightFailed, setLightFailed] = useState(false)

	// Error texts only: a change of the language must not restart the camera.
	const translate = useEffectEvent((key: string) => t(key))
	// A new function from the page must not restart the camera either, that would switch the light off.
	const reportCode = useEffectEvent((code: string) => onCodeDetected(code))
	/** The code in the picture that counts, or null. */
	const readCode = useEffectEvent((codes: Awaited<ReturnType<BarcodeDetector["detect"]>>, video: HTMLVideoElement) => {
		if (continuous) return codeFilter.accept(codesFromMiddle(codes, video.videoWidth, video.videoHeight), performance.now())
		const [code] = codes
		if (!code) hasDetectedCodeRef.current = false
		if (!code || hasDetectedCodeRef.current) return null
		hasDetectedCodeRef.current = true
		return code.rawValue
	})
	useEffect(() => {
		let isActive = true
		let lightTimer: number | undefined
		// Neither getUserMedia() nor play() has a time limit of its own.
		const slowTimer = window.setTimeout(() => setIsSlow(true), SLOW_START_MS)

		const stopScanner = () => {
			window.clearTimeout(slowTimer)
			window.clearTimeout(lightTimer)
			if (frameRef.current !== null) {
				cancelAnimationFrame(frameRef.current)
			}
			streamRef.current?.getTracks().forEach((track) => track.stop())
			streamRef.current = null
		}

		const scan = async (detector: BarcodeDetector) => {
			if (!isActive || !videoRef.current) return

			try {
				const video = videoRef.current
				const detectedCodes = await detector.detect(video)
				if (!isActive) return
				const detectedCode = readCode(detectedCodes, video)

				if (detectedCode !== null) {
					setError(null)
					setStatus("looking-up")
					try {
						await reportCode(detectedCode)
					} catch (lookupError) {
						if (isActive) {
							setStatus("scanning")
							setError(lookupError instanceof Error ? lookupError.message : translate("scanner.errors.lookup"))
						}
					} finally {
						if (isActive) {
							codeFilter.resume(performance.now())
							setStatus("scanning")
							frameRef.current = requestAnimationFrame(() => void scan(detector))
						}
					}
					return
				}
			} catch {
				if (isActive) {
					frameRef.current = requestAnimationFrame(() => void scan(detector))
				}
				return
			}

			if (isActive) {
				frameRef.current = requestAnimationFrame(() => void scan(detector))
			}
		}

		const startScanner = async () => {
			try {
				if (!navigator.mediaDevices?.getUserMedia) {
					throw new Error(translate("scanner.errors.unavailable"))
				}

				const stream = await navigator.mediaDevices.getUserMedia({
					video: { facingMode: { ideal: "environment" } },
					audio: false,
				})
				// The camera can answer after the scanner was closed or started again. Nothing else would stop it then.
				if (!videoRef.current || !isActive) {
					stream.getTracks().forEach((track) => track.stop())
					return
				}
				streamRef.current = stream
				videoRef.current.srcObject = stream
				await videoRef.current.play()
				if (!isActive) return
				window.clearTimeout(slowTimer)
				setIsSlow(false)
				setStatus("scanning")

				// Chrome only knows the capabilities a moment after the camera has started.
				const [track] = stream.getVideoTracks()
				const checkLight = () => setLightAvailable(hasLight(track))
				checkLight()
				lightTimer = window.setTimeout(checkLight, 1000)

				const detector = new BarcodeDetector()
				void scan(detector)
			} catch (cameraError) {
				// An attempt that was given up must not stop the camera of the next one.
				if (!isActive) return
				stopScanner()
				setStatus("error")
				setError(cameraError instanceof Error ? cameraError.message : translate("scanner.errors.access"))
			}
		}

		void startScanner()

		return () => {
			isActive = false
			stopScanner()
		}
	}, [attempt, codeFilter])

	const startAgain = () => {
		setIsSlow(false)
		setAttempt((current) => current + 1)
	}

	const switchLight = async () => {
		const track = streamRef.current?.getVideoTracks()[0]
		if (!track) return
		const next = !lightOn
		try {
			await track.applyConstraints({ advanced: [{ torch: next } as MediaTrackConstraintSet] })
			setLightOn(next)
			setLightFailed(false)
		} catch {
			setLightFailed(true)
		}
	}

	return (
		<div className="w-full">
			<div className="mb-4 flex items-center justify-between gap-4">
				<div>
					<h2 className="flex items-center gap-2 text-lg font-semibold">
						<Camera className="size-5" />
						{t("scanner.title")}
					</h2>
					<p className="mt-1 text-sm text-muted-foreground">
						{status === "scanning" ? t("scanner.description") : status === "looking-up" ? t("scanner.lookingUp") : t("scanner.preparing")}
					</p>
				</div>
				<Button aria-label={t("scanner.close")} className="px-5" variant={"outline"} onClick={onClose}>
					{t("scanner.cancel")}
				</Button>
			</div>

			<div className="relative mx-auto aspect-square w-full max-w-2xl overflow-hidden rounded-lg bg-slate-950">
				<video ref={videoRef} className="size-full object-cover" muted playsInline />
				{(status === "starting" || (status === "looking-up" && !waiting)) && (
					<div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-slate-950/80 text-white">
						<LoaderCircle className="size-7 animate-spin" />
						<span className="text-sm">{status === "looking-up" ? t("scanner.lookingUp") : t("scanner.starting")}</span>
						{status === "starting" && isSlow && (
							<>
								<p role="status" className="max-w-sm px-6 text-center text-sm">{t("scanner.slowStart")}</p>
								<Button variant="secondary" onClick={startAgain}>
									<RotateCcw /> {t("scanner.startAgain")}
								</Button>
							</>
						)}
					</div>
				)}
				{status === "error" && (
					<div className="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-white">
						{error}
					</div>
				)}
				{status === "scanning" && error && (
					<div className="absolute inset-x-4 bottom-4 flex items-center justify-between gap-3 rounded-md bg-slate-950/85 p-3 text-left text-sm text-white">
						<span>{error}</span>
						<Button
							aria-label={t("scanner.retry")}
							size="icon"
							variant="ghost"
							onClick={() => {
								setError(null)
								hasDetectedCodeRef.current = false
								codeFilter.forget()
							}}
						>
							<RotateCcw />
						</Button>
					</div>
				)}
				{lightAvailable && status !== "error" && (
					<Button
						aria-label={t("scanner.light")}
						aria-pressed={lightOn}
						title={t("scanner.light")}
						size="icon"
						variant="ghost"
						className={`absolute top-3 right-3 z-10 size-11 rounded-full ${lightOn
							? "bg-white text-slate-950 hover:bg-white hover:text-slate-950 dark:hover:bg-white"
							: "bg-slate-950/60 text-white hover:bg-slate-950/80 hover:text-white dark:hover:bg-slate-950/80"}`}
						onClick={() => void switchLight()}
					>
						<Zap className="size-5" />
					</Button>
				)}
				{status === "scanning" && (
					<div className="pointer-events-none absolute inset-x-8 inset-y-10" aria-hidden="true">
						<div className="absolute inset-x-0 top-0 h-1 animate-scanner-scan rounded-full bg-white/50" />
					</div>
				)}
			</div>

			{lightFailed && <p role="alert" className="mt-3 text-sm text-destructive">{t("scanner.errors.light")}</p>}

			{status === "error" && (
				<Button className="mt-4" variant="outline" onClick={onClose}>
					{t("scanner.close")}
				</Button>
			)}
		</div>
	)
}
