/**
 * Upload rules shared by the Documents page and the chat composer. They mirror the API
 * (ADR-0025; `max_file_bytes` and `max_files_per_request` defaults in backend settings) so a bad
 * file is reported before anything is sent. The server still enforces them.
 */
import { isDemo } from "./visitor";

export const ACCEPT = ".md,.txt,.pdf";
export const MAX_FILE_BYTES = 50 * 1024 * 1024;
export const MAX_FILES = 200;
/** The public demo takes less (ADR-0069). */
export const DEMO_MAX_FILE_BYTES = 5 * 1024 * 1024;
/** `max_request_bytes`: one upload request, all files together. */
export const MAX_REQUEST_BYTES = 51 * 1024 * 1024;
/** Left free in each request for the multipart boundaries and part headers. */
const MULTIPART_ROOM = 512 * 1024;
const MAX_FILENAME_CHARS = 255;
/** The API allows 200; the rest is room for " (12)". */
const MAX_NAME_CHARS = 190;

const EXTENSIONS = ACCEPT.split(",");

export function isSupported(filename: string): boolean {
  const dot = filename.lastIndexOf(".");
  // A bare ".md" has no extension on the server either.
  return dot > 0 && EXTENSIONS.includes(filename.slice(dot).toLowerCase());
}

/** Split `incoming` into files that can join `existing`, and a message for each that cannot. */
export function checkFiles(
  incoming: File[],
  existing: File[] = [],
): { accepted: File[]; problems: string[] } {
  const limit = isDemo() ? DEMO_MAX_FILE_BYTES : MAX_FILE_BYTES;
  const accepted: File[] = [];
  const problems: string[] = [];
  const same = (a: File, b: File) =>
    a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
  for (const file of incoming) {
    const name = file.name;
    if (!isSupported(name)) problems.push(`${name}: only .md, .txt and .pdf files can be added.`);
    else if (name.length > MAX_FILENAME_CHARS) problems.push(`${name}: the file name is too long.`);
    else if (file.size === 0) problems.push(`${name} is empty.`);
    else if (file.size > limit)
      problems.push(
        `${name} is larger than ${limit / 1024 / 1024} MB${isDemo() ? ", the most the demo takes" : ""}.`,
      );
    else if ([...existing, ...accepted].some((f) => same(f, file)))
      problems.push(`${name} is already attached.`);
    else if (existing.length + accepted.length >= MAX_FILES)
      problems.push(`${name}: at most ${MAX_FILES} files at a time.`);
    else accepted.push(file);
  }
  return { accepted, problems };
}

/** The upload requests for these files. The demo takes one file per request. */
export const uploadGroups = (files: File[]): File[][] =>
  isDemo() ? files.map((f) => [f]) : batches(files);

/** Group files into upload requests that stay under the server's request size limit. */
export function batches(files: File[], limit = MAX_REQUEST_BYTES - MULTIPART_ROOM): File[][] {
  const out: File[][] = [];
  let size = 0;
  for (const file of files) {
    if (out.length === 0 || size + file.size > limit) {
      out.push([]);
      size = 0;
    }
    out[out.length - 1].push(file);
    size += file.size;
  }
  return out;
}

/** Direction overrides and marks, which the server strips from file names. */
const BIDI = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;

/** A collection name from the first file: no extension, and not one that is already taken. */
export function collectionName(filename: string, taken: string[]): string {
  const stem = filename
    .replace(/\.[^.]*$/, "")
    .replace(/\p{Cc}/gu, "")
    .replace(BIDI, "")
    .trim();
  const base = [...stem].slice(0, MAX_NAME_CHARS).join("").trim() || "Attached files";
  const used = new Set(taken.map((n) => n.toLocaleLowerCase()));
  let name = base;
  for (let n = 2; used.has(name.toLocaleLowerCase()); n++) name = `${base} (${n})`;
  return name;
}
