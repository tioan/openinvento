// Turns the error format of the API ({ detail, code, params?, fields? }) into a text for the user.
// The backend answers in English with a stable code. The frontend translates the code (errors.<code>) and
// shows the English detail when it has no translation for a code. This file has no imports on purpose,
// so the tests of scripts/ can run it without the build.

export type Translate = (key: string, options?: Record<string, unknown>) => string

export type FieldError = { code: string; detail: string }

export type ErrorInfo = {
  code: string
  detail: string
  params: Record<string, unknown>
  fields: Record<string, FieldError[]>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function readFields(value: unknown): Record<string, FieldError[]> {
  const fields: Record<string, FieldError[]> = {}
  if (!isRecord(value)) return fields
  for (const [name, items] of Object.entries(value)) {
    if (!Array.isArray(items)) continue
    const errors = items.filter(
      (item): item is FieldError => isRecord(item) && typeof item.code === "string" && typeof item.detail === "string",
    )
    if (errors.length > 0) fields[name] = errors
  }
  return fields
}

/** Reads the error format from a response body. Returns null for bodies in another format. */
export function readErrorInfo(payload: unknown): ErrorInfo | null {
  if (!isRecord(payload) || typeof payload.code !== "string" || typeof payload.detail !== "string") return null
  return {
    code: payload.code,
    detail: payload.detail,
    params: isRecord(payload.params) ? payload.params : {},
    fields: readFields(payload.fields),
  }
}

function translateCode(code: string, detail: string, params: Record<string, unknown>, t: Translate) {
  if (code === "rate_limited" && params.retry_after !== undefined) {
    return t("errors.rate_limited_retry", { ...params, defaultValue: detail })
  }
  return t(`errors.${code}`, { ...params, defaultValue: detail })
}

/**
 * The text to show for an error of an API request. `error` is an ApiError (it has a `payload`), another Error or a
 * response body itself.
 */
export function apiErrorMessage(error: unknown, t: Translate): string {
  const payload = isRecord(error) && "payload" in error ? error.payload : error
  const info = readErrorInfo(payload)
  if (info) {
    if (info.code === "validation_error") {
      const first = Object.values(info.fields)[0]?.[0]
      if (first) return translateCode(first.code, first.detail, {}, t)
    }
    return translateCode(info.code, info.detail, info.params, t)
  }
  if (error instanceof Error && error.message) return error.message
  if (isRecord(error) && typeof error.message === "string" && error.message) return error.message
  return t("errors.server_error")
}
