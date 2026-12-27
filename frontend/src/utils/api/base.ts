import { fetchWithSsoLogin } from "./sso-login"
import i18n from "@/i18n"
import { formatLabelCode } from "@/utils/label-code"

type ApiMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE"

type RequestOptions = Omit<RequestInit, "body" | "method"> & {
  body?: unknown
  // Called with a successful response, for callers that need its headers.
  onResponse?: (response: Response) => void
}

export class ApiError extends Error {
  readonly payload: unknown;
  readonly status: number;

  constructor(
    message: string,
    payload: unknown,
    status: number,
  ) {
    super(message);
    this.name = "ApiError";
    
    this.payload = payload;
    this.status = status;
  }
}


const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? ""
const CSRF_ERROR_MESSAGE = "Your session expired. Please refresh the page and try again."
const CSRF_ORIGIN_ERROR_PREFIX = "CSRF configuration error: this origin is not trusted by the backend."

function normalizeBaseUrl(baseUrl: string) {
  return baseUrl.replace(/\/+$/, "")
}

function buildUrl(path: string) {
  if (/^https?:\/\//i.test(path)) {
    return path
  }

  const normalizedPath = path.startsWith("/") ? path : `/${path}`
  const baseUrl = normalizeBaseUrl(API_BASE_URL)

  if (!baseUrl) {
    return normalizedPath
  }

  return `${baseUrl}${normalizedPath}`
}

export function getApiUrl(path: string) {
  return buildUrl(path)
}

export function getMediaUrl(path: string | null | undefined) {
  if (!path) return null
  return buildUrl(path)
}

/** The small version of the photo of an entry, for lists and cards. */
export function getSmallPhotoUrl(image: string | null | undefined) {
  return getMediaUrl(image ? `${image}?small=1` : null)
}

function getCookie(name: string) {
  if (typeof document === "undefined") {
    return null
  }

  const cookie = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${name}=`))

  if (!cookie) {
    return null
  }

  return decodeURIComponent(cookie.slice(name.length + 1))
}

function isCsrfRejection(status: number, payload: unknown) {
  if (status !== 403) {
    return false
  }

  if (typeof payload === "string") {
    return /csrf verification failed|csrf cookie not set|csrf token/i.test(payload)
  }

  // Below /api/ the CSRF checks of Django and DRF answer with the code "csrf_failed". A rejected origin is left out:
  // a new token does not help there, getCsrfOriginErrorMessage explains it instead.
  const record = payload && typeof payload === "object" ? payload as Record<string, unknown> : null
  return record?.code === "csrf_failed"
    && !(typeof record.detail === "string" && /^csrf failed:\s*origin checking failed/i.test(record.detail))
}

/** Dispatched when the server refused something because of the role, which may just have changed. */
export const ROLE_REFUSED_EVENT = "openinvento:role-refused"

/** The code of an error of the API, see dev-docs/api-errors.md. */
export function getErrorCode(reason: unknown) {
  const payload = reason instanceof ApiError ? reason.payload : null
  const code = payload && typeof payload === "object" ? (payload as Record<string, unknown>).code : null
  return typeof code === "string" ? code : null
}

/** The errors that can come from any page, in the language of the user. */
function getTranslatedMessage(payload: unknown) {
  if (!payload || typeof payload !== "object") return null
  const { code, params } = payload as { code?: unknown; params?: { required?: string; code?: string; max?: number; unassigned?: number } }
  if (code === "last_inventory_admin") return i18n.t("apiErrors.lastInventoryAdmin")
  if (code === "entry_in_use_cant_move") return i18n.t("apiErrors.entryInUseCantMove")
  if (code === "managed_role_forbidden") return i18n.t("apiErrors.managedRoleForbidden")
  if (code === "entries_not_allowed_there") return i18n.t("apiErrors.entriesNotAllowedThere")
  if (code === "entries_identifier_taken") return i18n.t("apiErrors.entriesIdentifierTaken")
  if (code === "entries_would_lose_values") return i18n.t("apiErrors.entriesWouldLoseValues")
  if (code === "entries_changed_meanwhile") return i18n.t("apiErrors.entriesChangedMeanwhile")
  if (code === "contents_cannot_be_kept") return i18n.t("apiErrors.contentsCannotBeKept")
  if (code === "entries_in_use") return i18n.t("apiErrors.entriesInUse")
  if (code === "entries_without_field") return i18n.t("apiErrors.entriesWithoutField")
  if (code === "stock_only_for_articles") return i18n.t("apiErrors.stockOnlyForArticles")
  if (code === "entries_of_several_inventories") return i18n.t("apiErrors.entriesOfSeveralInventories")
  if (code === "inaccessible_items") return i18n.t("apiErrors.inaccessibleItems")
  if (code === "code_not_found") return i18n.t("apiErrors.codeNotFound")
  if (code === "label_unassigned") return i18n.t("apiErrors.labelUnassigned", { code: formatLabelCode(params?.code ?? "") })
  if (code === "label_already_used") return i18n.t("apiErrors.labelAlreadyUsed")
  if (code === "entry_has_label") return i18n.t("apiErrors.entryHasLabel")
  if (code === "label_not_from_batch") return i18n.t("apiErrors.labelNotFromBatch")
  if (code === "label_batch_elsewhere") return i18n.t("apiErrors.labelBatchElsewhere")
  if (code === "too_many_labels") return i18n.t("apiErrors.tooManyLabels", { max: params?.max, unassigned: params?.unassigned })
  if (code !== "role_insufficient") return null
  window.dispatchEvent(new Event(ROLE_REFUSED_EVENT))
  return i18n.t("apiErrors.roleInsufficient", { role: i18n.t(`roles.${params?.required ?? "admin"}.name`) })
}

function getPayloadMessage(payload: unknown) {
  if (!payload || typeof payload !== "object") {
    return null
  }

  const record = payload as Record<string, unknown>
  const fieldMessage = getFormatFieldMessage(record.fields)
  if (fieldMessage) return fieldMessage

  return typeof record.error === "string"
    ? record.error
    : typeof record.detail === "string"
      ? record.detail
      : getFieldErrorMessage(record)
}

// Field errors of the API error format: {"fields": {"name": [{"code": "...", "detail": "..."}]}}.
export function getFormatFieldMessage(fields: unknown, field?: string) {
  if (!fields || typeof fields !== "object") return null

  const entries = field === undefined
    ? Object.values(fields as Record<string, unknown>)
    : [(fields as Record<string, unknown>)[field]]
  for (const items of entries) {
    const first = Array.isArray(items) ? items[0] : null
    if (first && typeof first === "object" && typeof (first as Record<string, unknown>).detail === "string") {
      return (first as Record<string, string>).detail
    }
  }
  return null
}

// Endpoints that are not converted yet map field names to lists of messages, e.g. {"barcodes_input": ["..."]}.
function getFieldErrorMessage(record: Record<string, unknown>) {
  for (const value of Object.values(record)) {
    const message = Array.isArray(value) ? value[0] : value
    if (typeof message === "string" && message) return message
  }
  return null
}

function getRateLimitMessage(response: Response) {
  if (response.status !== 429) {
    return null
  }

  const retryAfter = response.headers.get("retry-after")
  const seconds = retryAfter ? Number.parseInt(retryAfter, 10) : NaN
  return Number.isFinite(seconds) && seconds > 0
    ? i18n.t("apiErrors.tooManyRequestsIn", { seconds })
    : i18n.t("apiErrors.tooManyRequests")
}

function getCsrfOriginErrorMessage(payload: unknown) {
  const detail = getPayloadMessage(payload)

  if (!detail || !/^csrf failed:\s*origin checking failed/i.test(detail)) {
    return null
  }

  return `${CSRF_ORIGIN_ERROR_PREFIX}\n\n${detail}\n\nAdd the frontend URL to the APP_URLS`
}

async function ensureCsrfCookie() {
  await fetchWithSsoLogin(buildUrl("/api/csrf/"), {
    credentials: "include",
  })
}

// Whole days like reservations are counted in this time zone, unless the inventory has one, see backend/inventory/days.py.
function withTimeZone(init?: HeadersInit) {
  const headers = new Headers(init)
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  if (timeZone) headers.set("X-Timezone", timeZone)
  return headers
}

async function request<T>(
  method: ApiMethod,
  path: string,
  options: RequestOptions = {},
  csrfRetried = false,
): Promise<T> {
  const { onResponse, ...init } = options
  const headers = withTimeZone(init.headers)

  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrfToken = getCookie("csrftoken")

    if (!csrfToken) {
      await ensureCsrfCookie()
    }

    const refreshedToken = getCookie("csrftoken")
    if (!refreshedToken) {
      throw new Error("Unable to read the Django CSRF cookie.")
    }

    headers.set("X-CSRFToken", refreshedToken)
    if (!(options.body instanceof FormData)) {
      headers.set("Content-Type", "application/json")
    }
  }

  const response = await fetchWithSsoLogin(buildUrl(path), {
    ...init,
    method,
    credentials: "include",
    headers,
    body: init.body === undefined || init.body instanceof FormData
      ? init.body as BodyInit | undefined
      : JSON.stringify(init.body),
  })

  const contentType = response.headers.get("content-type") ?? ""
  const payload = contentType.includes("application/json")
    ? await response.json()
    : ["application/pdf", "application/zip", "image/png", "text/csv"].some((type) => contentType.includes(type))
      ? await response.blob()
    : await response.text()

  if (isCsrfRejection(response.status, payload) && !csrfRetried) {
    await ensureCsrfCookie()
    return request<T>(method, path, options, true)
  }

  if (!response.ok) {
    const csrfOriginErrorMessage = getCsrfOriginErrorMessage(payload)
    const rateLimitMessage = getRateLimitMessage(response)
    const message = csrfOriginErrorMessage
      ?? (isCsrfRejection(response.status, payload)
        ? CSRF_ERROR_MESSAGE
        : rateLimitMessage
          ? rateLimitMessage
        : getTranslatedMessage(payload)
          ?? getPayloadMessage(payload)
          ?? (typeof payload === "string" && payload
            ? payload
            : `Request failed with status ${response.status}`))

    if (csrfOriginErrorMessage && typeof window !== "undefined") {
      window.alert(csrfOriginErrorMessage)
    }

    throw new ApiError(message, payload, response.status)
  }

  onResponse?.(response)
  return payload as T
}

export async function fetchData<T>(path: string, options?: RequestOptions) {
  return request<T>("GET", path, options)
}

// Filename from a Content-Disposition header, e.g. one with the date of a backup.
function getContentDispositionFilename(header: string | null) {
  const match = header?.match(/filename="([^"]+)"/)
  return match?.[1] ?? null
}

// The server's filename wins over the fallback filename.
export async function downloadFile(path: string, filename: string) {
  const response = await fetchWithSsoLogin(buildUrl(path), { credentials: "include", headers: withTimeZone() })
  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? ""
    const payload = contentType.includes("application/json") ? await response.json() : await response.text()
    const message = getRateLimitMessage(response)
      ?? getTranslatedMessage(payload)
      ?? getPayloadMessage(payload)
      ?? (typeof payload === "string" && payload ? payload : `Request failed with status ${response.status}`)
    throw new ApiError(message, payload, response.status)
  }

  saveFile(await response.blob(), response, filename)
}

/** The same for a request with a body, for example a long list of entries. */
export async function downloadFileWith(path: string, body: unknown, filename: string) {
  let response: Response | undefined
  const file = await postData<Blob>(path, body, { onResponse: (received) => { response = received } })
  saveFile(file, response, filename)
}

function saveFile(file: Blob, response: Response | undefined, filename: string) {
  const objectUrl = URL.createObjectURL(file)
  const link = document.createElement("a")
  link.href = objectUrl
  link.download = getContentDispositionFilename(response?.headers.get("content-disposition") ?? null) ?? filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0)
}

export async function postData<T>(path: string, body?: unknown, options?: RequestOptions) {
  return request<T>("POST", path, {
    ...options,
    body,
  })
}

export async function putData<T>(path: string, body?: unknown, options?: RequestOptions) {
  return request<T>("PUT", path, {
    ...options,
    body,
  })
}

export async function deleteData<T>(path: string, queryParams?: Record<string, unknown>, options?: RequestOptions) {
  const query = queryParams
    ? new URLSearchParams(
        Object.entries(queryParams).map(([key, value]) => [key, String(value)]),
      ).toString()
    : ""

  return request<T>("DELETE", path + (query ? `?${query}` : ""), options)
}

export async function patchData<T>(path: string, body?: unknown, options?: RequestOptions) {
  return request<T>("PATCH", path, {
    ...options,
    body,
  })
}
