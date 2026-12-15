import { createCn } from "cn/config";

export const cn = createCn();

/**
 * Returns a normalized `https://` URL string, or `null` if the input is invalid or uses a
 * disallowed scheme such as `javascript:` or `data:`.
 */
export function safeExternalUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw.trim());
    if (parsed.protocol !== "https:") return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

const DATE_ONLY_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Formats an ISO timestamp or YYYY-MM-DD calendar date into a concise human-readable label.
 * Date-only strings stay pinned to their calendar day instead of shifting across local timezones.
 */
export function formatDateTime(iso: string): string {
  const trimmed = iso.trim();
  if (DATE_ONLY_PATTERN.test(trimmed)) {
    const parsed = new Date(`${trimmed}T12:00:00Z`);
    if (Number.isNaN(parsed.getTime())) return iso;
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    }).format(parsed);
  }
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

/** Returns the browser's IANA time zone name, falling back to UTC. */
export function getBrowserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/**
 * Returns the YYYY-MM-DD calendar day for a due date or RFC 3339 timestamp in the given time zone.
 * Date-only YYYY-MM-DD values are returned unchanged so tasks never shift across days.
 */
export function calendarDayKey(isoOrDate: string, timeZone: string): string {
  const trimmed = isoOrDate.trim();
  if (DATE_ONLY_PATTERN.test(trimmed)) return trimmed;
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return trimmed.slice(0, 10);
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(parsed);
  } catch {
    return trimmed.slice(0, 10);
  }
}

/** Returns today's YYYY-MM-DD calendar date in the given IANA time zone. */
export function todayCalendarDay(timeZone: string, now: Date = new Date()): string {
  return calendarDayKey(now.toISOString(), timeZone);
}

/** Adds `days` calendar days to a `YYYY-MM-DD` date string without timezone drift. */
export function addCalendarDays(isoDate: string, days: number): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
  if (!match) return isoDate;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const shifted = new Date(Date.UTC(year, month - 1, day + days, 12, 0, 0));
  const yyyy = String(shifted.getUTCFullYear()).padStart(4, "0");
  const mm = String(shifted.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(shifted.getUTCDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

/** Formats a `YYYY-MM-DD` date as a compact cutoff label (e.g., `"Thu Dec 10"`). */
export function formatShortCutoffLabel(isoDate: string): string {
  const parsed = new Date(`${isoDate.trim()}T12:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return isoDate;
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  })
    .format(parsed)
    .replace(",", "");
}

/** Normalizes a Dropbox folder path by trimming whitespace and removing trailing slashes. */
export function normalizeSummaryFolder(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const withoutTrailing = trimmed.length > 1 ? trimmed.replace(/\/+$/, "") : trimmed;
  return withoutTrailing.startsWith("/") ? withoutTrailing : `/${withoutTrailing}`;
}

export function localTimeParts(iso: string): { date: string; time: string } {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return { date: "", time: "" };
  const date = [
    String(parsed.getFullYear()).padStart(4, "0"),
    twoDigits(parsed.getMonth() + 1),
    twoDigits(parsed.getDate()),
  ].join("-");
  return { date, time: twoDigits(parsed.getHours()) + ":" + twoDigits(parsed.getMinutes()) };
}

function twoDigits(value: number) {
  return String(value).padStart(2, "0");
}

export function localTimeToIso(date: string, time: string): string {
  if (!DATE_ONLY_PATTERN.test(date) || !/^\d{2}:\d{2}$/.test(time)) return "";
  const instant = new Date(date + "T" + time);
  if (Number.isNaN(instant.getTime())) return "";
  const iso = instant.toISOString().replace(".000Z", "Z");
  // Date normalizes nonexistent wall times during spring-forward.
  const parts = localTimeParts(iso);
  return parts.date === date && parts.time === time ? iso : "";
}

export function tomorrowLocal() {
  return addCalendarDays(todayCalendarDay(getBrowserTimeZone()), 1);
}

/** Formats an event's month/day stub (e.g., `{ month: "NOV", day: "29" }`). */
export function dateStubUtc(iso: string): { month: string; day: string } {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return { month: "TBD", day: "--" };
  const month = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })
    .format(parsed)
    .toUpperCase();
  const day = String(parsed.getUTCDate());
  return { month, day };
}

/** Computes a short duration label (e.g., `"45 min"` or `"1h 30m"`), or `null` if invalid. */
export function formatDuration(startIso: string, endIso: string): string | null {
  const startMs = Date.parse(startIso);
  const endMs = Date.parse(endIso);
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs <= startMs) return null;
  const totalMinutes = Math.round((endMs - startMs) / 60_000);
  if (totalMinutes < 60) return `${totalMinutes} min`;
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  return mins === 0 ? `${hours} hr` : `${hours}h ${mins}m`;
}

/** Formats a `YYYY-MM-DD` date string into a friendly day heading (e.g., `"Mon, Nov 30"`). */
export function formatDayHeading(isoOrDate: string): string {
  const normalized = isoOrDate.includes("T") ? isoOrDate : `${isoOrDate}T12:00:00Z`;
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return isoOrDate;
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(parsed);
}

/** Returns 1–2 uppercase initials for a person's name. */
export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  const first = parts[0]?.[0] ?? "";
  const second = parts.length > 1 ? (parts.at(-1)?.[0] ?? "") : (parts[0]?.[1] ?? "");
  return `${first}${second}`.toUpperCase();
}

const AVATAR_TONES = [
  "bg-trello-surface text-trello",
  "bg-calendar-surface text-calendar",
  "bg-dropbox-surface text-dropbox",
  "bg-warning-surface text-warning",
  "bg-muted text-foreground",
] as const;

export function avatarToneClass(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  return AVATAR_TONES[hash % AVATAR_TONES.length] ?? AVATAR_TONES[0];
}
