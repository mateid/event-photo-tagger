import { reactive } from 'vue'

export interface Person { id: number; name: string; faces: number; photos: number; cover: number | null }
export interface Face {
  id: number; x: number | null; y: number; w: number; h: number
  status: 'new' | 'named' | 'unknown' | 'ignored'; person_id: number | null; manual: number; blurry: number
}
export interface Photo { id: number; name: string; width: number; height: number }
export interface PhotoDetail extends Photo { folder: string; faces: Face[] }
export interface Group { kind: 'suggest' | 'cluster'; person_id: number | null; low: boolean; faces: { id: number; photo_id: number }[] }
/** What the name picker returns: an existing person, or a new name to create. */
export type Pick = { person_id: number } | { name: string }

export const store = reactive({
  authed: null as boolean | null,
  people: [] as Person[],
  folders: [] as string[],
  left: 0,
  /** Unlabeled faces the blur slider is skipping. */
  blurry: 0,
  total: 0,
  canUndo: false,
  /** Bumped after undo so open screens reload. */
  revision: 0,
  toast: null as { text: string; undo: boolean; error: boolean } | null,
})

// One id per tab. crypto.randomUUID is unavailable on plain-http pages.
export const client = sessionStorage.client ??=
  Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, '0')).join('')

export async function api<T = any>(path: string, body?: object, method = body ? 'POST' : 'GET'): Promise<T> {
  let res: Response
  try {
    res = await fetch('/api' + path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify({ client, ...body }) : undefined,
    })
  } catch {
    throw new Error("Can't reach the app. Is the host PC on and running it?")
  }
  if (res.status === 401) store.authed = false
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail
    throw new Error(typeof detail === 'string' ? detail : res.status === 401 ? 'Enter the PIN again' : `Request failed (${res.status})`)
  }
  return res.json()
}

export async function refresh() {
  const s = await api('/state?client=' + client)
  Object.assign(store, { authed: true, people: s.people, folders: s.folders, left: s.left, blurry: s.blurry, total: s.total, canUndo: s.can_undo })
}

let timer = 0
export function toast(text: string, opts: { undo?: boolean; error?: boolean } = {}) {
  clearTimeout(timer)
  store.toast = { text, undo: !!opts.undo, error: !!opts.error }
  timer = window.setTimeout(() => (store.toast = null), opts.error ? 7000 : 5000)
}

/** Run an action, showing failures as a toast. Returns undefined on failure. */
export async function attempt<T>(fn: () => Promise<T>): Promise<T | undefined> {
  try { return await fn() } catch (e) { toast((e as Error).message, { error: true }) }
}

export async function undo() {
  await attempt(async () => {
    await api('/undo', {})
    await refresh()
    store.revision++
    toast('Undone')
  })
}

export const person = (id: number | null) => store.people.find(p => p.id === id)
export const img = (kind: 'thumb' | 'preview' | 'face', id: number) => `/api/img/${kind}/${id}`
export const plural = (n: number, one: string, many = one + 's') => `${n.toLocaleString()} ${n === 1 ? one : many}`
export const typing = (e: KeyboardEvent) => (e.target as HTMLElement)?.matches?.('input, select, textarea')
