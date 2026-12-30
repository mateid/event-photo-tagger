<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, attempt, img, person, plural, refresh, store, toast, typing, type Group, type Pick } from '../api'
import BlurSlider from '../components/BlurSlider.vue'
import FaceGrid from '../components/FaceGrid.vue'
import PersonPicker from '../components/PersonPicker.vue'
import PhotoViewer from '../components/PhotoViewer.vue'

const group = ref<Group | null>()
const groupsLeft = ref(0)
const otherBusy = ref(0)
const excluded = ref(new Set<number>())
const other = ref(false)
const working = ref(false)
const failed = ref(false)
const blurOpen = ref(false)
let shownAt = 0
const viewing = ref<{ id: number; photo_id: number }>()

const suggested = computed(() => (group.value?.kind === 'suggest' ? person(group.value.person_id) : undefined))
const chosen = computed(() => group.value?.faces.filter(f => !excluded.value.has(f.id)).map(f => f.id) ?? [])
const all = computed(() => group.value?.faces.map(f => f.id) ?? [])

async function next() {
  failed.value = false
  const r = await attempt(() => api('/queue/next', {}))
  if (!r) { failed.value = true; return }
  excluded.value = new Set()
  other.value = false
  group.value = r.group
  groupsLeft.value = r.groups_left
  otherBusy.value = r.busy
  shownAt = performance.now()
  scrollTo({ top: 0 })
}
async function run(fn: () => Promise<string | void>) {
  if (working.value || !group.value) return
  working.value = true
  await attempt(async () => {
    const text = await fn()
    await refresh()
    await next()
    if (text) toast(text, { undo: true })
  })
  working.value = false
}
const label = (body: object, text: (saved: number) => string) => run(async () => {
  const r = await api('/label', { face_ids: chosen.value, only_new: true, ...body })
  return r.saved ? text(r.saved) + (r.conflicts ? ` (${r.conflicts} were already labeled)` : '') : 'Someone already labeled these'
})
const save = (pick: Pick) => label({ action: 'name', ...pick, rejected: [...excluded.value] },
  n => `Saved ${plural(n, 'face')} as ${'name' in pick ? pick.name : person(pick.person_id)?.name}`)
const yes = () => suggested.value && chosen.value.length && save({ person_id: suggested.value.id })
const no = () => run(async () => {
  const name = suggested.value!.name
  await api('/label', { face_ids: all.value, action: 'reject', person_id: suggested.value!.id })
  return `OK, not ${name}`
})
const skip = () => run(async () => { await api('/queue/skip', { face_ids: all.value }) })
function toggle(id: number) { excluded.value.has(id) ? excluded.value.delete(id) : excluded.value.add(id) }

function key(e: KeyboardEvent) {
  if (viewing.value || typing(e) || e.ctrlKey || e.metaKey || e.altKey || e.repeat || !suggested.value || other.value || blurOpen.value) return
  if ((e.target as HTMLElement).closest('button, a') && e.key === 'Enter') return
  if (performance.now() - shownAt < 400) return // a double press shouldn't answer an unseen question
  if (e.key === 'Enter' || e.key === 'y') yes()
  else if (e.key === 'n') no()
}
async function closed(changed: boolean) {
  viewing.value = undefined
  if (changed) await next()
}
watch(() => store.revision, () => { if (!viewing.value) next() })
let ping = 0
onMounted(() => {
  next()
  ping = window.setInterval(() => { if (group.value && !document.hidden) api('/queue/ping', {}).catch(() => {}) }, 45000)
  addEventListener('keydown', key)
})
onUnmounted(() => { clearInterval(ping); removeEventListener('keydown', key); api('/queue/release', {}).catch(() => {}) })
</script>

<template>
  <main class="page">
    <div class="blur">
      <button :aria-expanded="blurOpen" @click="blurOpen = !blurOpen">Blur limit<template v-if="store.blurry">: skipping {{ plural(store.blurry, 'face') }}</template></button>
    </div>
    <BlurSlider v-if="blurOpen" @saved="next" @close="blurOpen = false" />
    <div v-if="failed && !group" class="empty"><h1>Couldn't load faces</h1><button @click="next">Try again</button></div>
    <div v-else-if="group === null" class="empty">
      <template v-if="otherBusy"><h1>Almost done</h1><p>The last faces are open on another device.</p><button @click="next">Check again</button></template>
      <template v-else><h1>{{ store.blurry ? 'Every clear face is labeled' : 'Every face is labeled' }}</h1><RouterLink class="btn primary" to="/photos">Find photos</RouterLink></template>
    </div>
    <template v-else-if="group">
      <div class="ask">
        <div class="title">
          <img v-if="suggested?.cover" class="ref" :src="img('face', suggested.cover)" :alt="suggested.name" />
          <div>
            <h1>{{ suggested ? `Is this ${suggested.name}?` : 'Who is this?' }}</h1>
            <p class="soft">
              {{ plural(group.faces.length, group.faces.length > 1 ? 'similar face' : 'face') }}<template v-if="group.faces.length > 1">. Tap any that don't belong.</template>
              <template v-if="group.low"> Only unclear or partial faces are left, so you can stop any time.</template>
            </p>
          </div>
          <p class="left soft">{{ plural(store.left, 'face') }} left<template v-if="groupsLeft"><br /><span> about {{ plural(groupsLeft, 'question') }}, then unclear ones</span></template></p>
        </div>
        <div v-if="suggested && !other" class="row">
          <button class="primary" :disabled="working || !chosen.length" @click="yes">Yes{{ group.faces.length > 1 ? `, ${chosen.length === all.length ? 'all ' : ''}${chosen.length}` : '' }}</button>
          <button :disabled="working" @click="no">No{{ group.faces.length > 1 ? ', none' : '' }}</button>
          <button :disabled="working" @click="other = true">Someone else</button>
          <button class="plain" :disabled="working" @click="skip">Skip</button>
        </div>
        <template v-else>
          <PersonPicker :key="group.faces[0].id" focus :disabled="working || !chosen.length" @pick="save" />
          <div class="row">
            <button :disabled="working" @click="skip">Skip</button>
            <button :disabled="working || !chosen.length" @click="label({ action: 'unknown' }, n => `Marked ${plural(n, 'face')} as unknown`)">Don't know</button>
            <button :disabled="working || !chosen.length" @click="label({ action: 'ignored' }, n => `Marked ${n} as not a face`)">Not a face</button>
          </div>
        </template>
      </div>
      <FaceGrid :faces="group.faces" :marked="excluded" mode="exclude" @toggle="toggle" @open="f => (viewing = f)" />
    </template>
    <PhotoViewer v-if="viewing" :ids="[viewing.photo_id]" :start="viewing.photo_id" :highlight="viewing.id" @close="closed" />
  </main>
</template>

<style scoped>
.blur { display: flex; justify-content: flex-end; margin-bottom: 8px; }
.ask { display: grid; gap: 14px; margin-bottom: 20px; }
.title { display: flex; gap: 14px; align-items: center; }
.title p { margin: 4px 0 0; }
.left { margin-left: auto !important; text-align: right; flex: none; font-size: .9rem; }
.ref { width: 72px; height: 72px; border-radius: 50%; object-fit: cover; }
@media (max-width: 600px) { .title { flex-wrap: wrap; } .title > div { flex: 1; min-width: 0; } .left { width: 100%; text-align: left; margin: 0 !important; } .left br { display: none; } .left span::before { content: '· '; } }
</style>
