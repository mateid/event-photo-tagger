<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, attempt, img, person, refresh, store, toast, typing, type Face, type PhotoDetail, type Pick } from '../api'
import PersonPicker from './PersonPicker.vue'

const props = defineProps<{ ids: number[]; start: number; highlight?: number }>()
const emit = defineEmits<{ close: [changed: boolean] }>()

const at = ref(Math.max(0, props.ids.indexOf(props.start)))
const photo = ref<PhotoDetail>()
const selected = ref<number>()
const boxes = ref(true)
const adding = ref<'' | 'draw' | 'name'>('')
const drawn = ref<{ x: number; y: number; w: number; h: number }>()
const dialog = ref<HTMLElement>()
let changed = false

const face = computed(() => photo.value?.faces.find(f => f.id === selected.value))
const boxed = computed(() => photo.value?.faces.filter(f => f.x !== null) ?? [])
const loose = computed(() => photo.value?.faces.filter(f => f.x === null) ?? [])
const taken = computed(() => photo.value?.faces.flatMap(f => f.person_id ?? []) ?? [])
const label = (f: Face) => person(f.person_id)?.name ?? (f.status === 'unknown' ? 'Unknown' : f.status === 'ignored' ? 'Not a face' : '?')
const pct = (b: { x: number | null; y: number; w: number; h: number }) =>
  ({ left: b.x! * 100 + '%', top: b.y * 100 + '%', width: b.w * 100 + '%', height: b.h * 100 + '%' })

async function load() {
  const id = props.ids[at.value]
  const p = await attempt(() => api<PhotoDetail>('/photos/' + id))
  if (p && id === props.ids[at.value]) photo.value = p
}
watch(at, () => { selected.value = undefined; cancelAdd(); photo.value = undefined; load() })
watch(() => store.revision, () => { changed = true; load() })

function go(step: number) { at.value = Math.min(props.ids.length - 1, Math.max(0, at.value + step)) }
function cancelAdd() { adding.value = ''; drawn.value = undefined }

async function change(text: string, fn: () => Promise<unknown>) {
  await attempt(async () => {
    await fn()
    changed = true
    selected.value = undefined
    cancelAdd()
    await Promise.all([refresh(), load()])
    toast(text, { undo: true })
  })
}
const setFace = (body: object, text: string) => change(text, () => api('/label', { face_ids: [face.value!.id], ...body }))
const removeTag = (f: Face) => change('Tag removed', () => api(`/tags/${f.id}/delete`, {}))
const addTag = (pick: Pick) => change('Tag added', () => api(`/photos/${photo.value!.id}/tags`, { ...pick, box: drawn.value }))

// Drawing a box for someone the detector missed
let origin: { x: number; y: number } | null = null
function point(e: PointerEvent) {
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
  const c = (v: number) => Math.min(1, Math.max(0, v))
  return { x: c((e.clientX - r.left) / r.width), y: c((e.clientY - r.top) / r.height) }
}
function down(e: PointerEvent) {
  if (adding.value !== 'draw') return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  origin = point(e)
}
function move(e: PointerEvent) {
  if (!origin) return
  const p = point(e)
  drawn.value = { x: Math.min(p.x, origin.x), y: Math.min(p.y, origin.y), w: Math.abs(p.x - origin.x), h: Math.abs(p.y - origin.y) }
}
function up() {
  if (!origin) return
  origin = null
  if (drawn.value && drawn.value.w > 0.01 && drawn.value.h > 0.01) adding.value = 'name'
  else drawn.value = undefined
}

// Swipe between photos
let touch: { x: number; y: number } | null = null
function touchStart(e: TouchEvent) {
  touch = adding.value !== 'draw' && e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null
}
function touchEnd(e: TouchEvent) {
  if (!touch || (window.visualViewport?.scale ?? 1) > 1.05) return
  const dx = e.changedTouches[0].clientX - touch.x, dy = e.changedTouches[0].clientY - touch.y
  if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) go(dx < 0 ? 1 : -1)
}

function key(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (selected.value || adding.value) { selected.value = undefined; cancelAdd() } else close()
  } else if (typing(e)) return
  else if (e.key === 'ArrowLeft') go(-1)
  else if (e.key === 'ArrowRight') go(1)
}
// The phone's back gesture closes the viewer instead of leaving the page.
const close = () => history.back()
const popped = () => emit('close', changed)
let returnTo: Element | null = null
onMounted(async () => {
  returnTo = document.activeElement
  history.pushState({ ...history.state }, '')
  addEventListener('popstate', popped)
  addEventListener('keydown', key)
  document.body.style.overflow = 'hidden'
  dialog.value?.focus()
  await load()
  selected.value = props.highlight
})
onUnmounted(() => {
  removeEventListener('popstate', popped)
  removeEventListener('keydown', key)
  document.body.style.overflow = ''
  ;(returnTo as HTMLElement | null)?.focus?.({ preventScroll: true })
})
</script>

<template>
  <Teleport to="body">
    <div ref="dialog" class="viewer" role="dialog" aria-modal="true" aria-label="Photo" tabindex="-1">
      <div class="top">
        <button @click="close">← Back</button>
        <span class="name">{{ photo?.name }}</span>
        <button :aria-pressed="boxes" @click="boxes = !boxes">{{ boxes ? 'Hide names' : 'Show names' }}</button>
        <a v-if="photo" class="btn" :href="`/api/original/${photo.id}`">Download</a>
      </div>
      <div class="stage" @touchstart.passive="touchStart" @touchend.passive="touchEnd">
        <div v-if="photo" class="frame" :class="{ drawing: adding === 'draw' }" :style="{ '--r': photo.width / photo.height }"
          @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="up">
          <img :src="img('preview', photo.id)" :alt="photo.name" draggable="false" />
          <template v-if="boxes && adding !== 'draw'">
            <button v-for="f in boxed" :key="f.id" class="box" :class="[f.status, { on: f.id === selected, ignored: f.blurry }]" :style="pct(f)"
              :aria-label="label(f)" @click="cancelAdd(); selected = f.id === selected ? undefined : f.id">
              <span v-if="f.status !== 'ignored' && !f.blurry">{{ label(f) }}</span>
            </button>
          </template>
          <div v-if="drawn" class="box on" :style="pct(drawn)" />
        </div>
        <button v-if="at > 0" class="nav prev" aria-label="Previous photo" @click="go(-1)">‹</button>
        <button v-if="at < ids.length - 1" class="nav next" aria-label="Next photo" @click="go(1)">›</button>
      </div>
      <div class="panel">
        <template v-if="face">
          <div class="row">
            <img v-if="face.x !== null" class="avatar" :src="img('face', face.id)" alt="" />
            <strong>{{ face.person_id ? label(face) : 'Who is this?' }}</strong>
            <template v-if="face.manual"><button class="danger" @click="removeTag(face)">Remove tag</button></template>
            <template v-else>
              <button v-if="face.status !== 'new'" @click="setFace({ action: 'new' }, 'Label cleared')">Clear label</button>
              <button v-if="face.status !== 'unknown'" @click="setFace({ action: 'unknown' }, 'Marked as unknown')">Don't know</button>
              <button v-if="face.status !== 'ignored'" @click="setFace({ action: 'ignored' }, 'Marked as not a face')">Not a face</button>
            </template>
            <button class="plain" @click="selected = undefined">Cancel</button>
          </div>
          <PersonPicker :key="face.id" focus :exclude="taken" :placeholder="face.person_id ? 'Change to…' : 'Type a name'"
            @pick="p => setFace({ action: 'name', ...p }, 'Saved')" />
        </template>
        <template v-else-if="adding">
          <div class="row">
            <strong>{{ adding === 'draw' ? 'Drag a box around the person' : 'Who is it?' }}</strong>
            <button v-if="adding === 'draw'" @click="adding = 'name'">Tag without a box</button>
            <button class="plain" @click="cancelAdd">Cancel</button>
          </div>
          <PersonPicker v-if="adding === 'name'" focus :exclude="taken" @pick="addTag" />
        </template>
        <div v-else class="row">
          <span v-for="f in loose" :key="f.id" class="row"><button @click="selected = f.id">{{ label(f) }}</button></span>
          <button @click="adding = 'draw'">+ Tag someone else</button>
          <span class="soft">{{ at + 1 }} of {{ ids.length }}</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.viewer { position: fixed; inset: 0; z-index: 20; background: var(--bg); display: grid; grid-template: auto minmax(0, 1fr) auto / minmax(0, 1fr); outline: 0; }
.top { display: flex; gap: 8px; align-items: center; padding: 8px; }
.name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--soft); }
.stage { position: relative; container-type: size; display: grid; place-items: center; overflow: hidden; background: #141210; }
.frame { position: relative; aspect-ratio: var(--r); width: min(100cqw, 100cqh * var(--r)); }
.frame img { width: 100%; height: 100%; display: block; user-select: none; }
.drawing { touch-action: none; cursor: crosshair; }
.box { position: absolute; padding: 0; min-height: 0; background: none; border: 2px solid #ffffffb0; border-radius: 6px; box-shadow: 0 0 0 1px #0006; }
.box span { position: absolute; top: calc(100% + 3px); left: 50%; transform: translateX(-50%); background: #000b; color: #fff; font-size: .8rem; line-height: 1.3; padding: 1px 6px; border-radius: 4px; }
.box.new, .box.unknown { border-style: dashed; }
.box.ignored { opacity: .35; border-style: dotted; }
.box.on { border: 3px solid #ffb38a; opacity: 1; z-index: 1; }
.nav { position: absolute; top: 50%; translate: 0 -50%; width: 44px; height: 64px; padding: 0; background: #0008; color: #fff; border: 0; font-size: 2rem; }
.prev { left: 8px; } .next { right: 8px; }
.panel { padding: 10px 12px max(10px, env(safe-area-inset-bottom)); display: grid; gap: 8px; max-height: 45dvh; overflow: auto; }
@media (max-width: 600px) { .top .name { visibility: hidden; padding: 0; } .top button, .top .btn { padding: 0 12px; } }
</style>
