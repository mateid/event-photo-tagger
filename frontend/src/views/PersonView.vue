<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, attempt, person, plural, refresh, store, toast, type Pick } from '../api'
import FaceGrid from '../components/FaceGrid.vue'
import PersonPicker from '../components/PersonPicker.vue'
import PhotoViewer from '../components/PhotoViewer.vue'

const props = defineProps<{ id: number }>()
const router = useRouter()
const who = computed(() => person(props.id))
const faces = ref<{ id: number; photo_id: number; boxed: number }[]>([])
const selected = ref(new Set<number>())
const panel = ref<'' | 'rename' | 'merge' | 'delete'>('')
const name = ref('')
const viewing = ref<{ id: number; photo_id: number }>()
const shown = computed(() => faces.value.filter(f => f.boxed))
const loose = computed(() => faces.value.length - shown.value.length)

async function load() {
  selected.value = new Set()
  faces.value = (await attempt(() => api(`/people/${props.id}/faces`))) ?? []
}
watch([() => props.id, () => store.revision], () => { if (!viewing.value) load() }, { immediate: true })
function open(p: typeof panel.value) { panel.value = panel.value === p ? '' : p; name.value = who.value?.name ?? '' }
function toggle(id: number) { selected.value.has(id) ? selected.value.delete(id) : selected.value.add(id) }

const rename = () => attempt(async () => {
  await api(`/people/${props.id}`, { name: name.value }, 'PATCH')
  await refresh(); panel.value = ''; toast('Renamed', { undo: true })
})
const remove = (into: number | null) => attempt(async () => {
  const old = who.value?.name
  await api(`/people/${props.id}/remove`, { into })
  await refresh()
  await router.replace(into ? `/people/${into}` : '/people')
  panel.value = ''
  toast(into ? `Merged ${old} into ${person(into)?.name}` : `Removed ${old}`, { undo: true })
})
const move = (body: object, text: string) => attempt(async () => {
  await api('/label', { face_ids: [...selected.value], ...body })
  await Promise.all([refresh(), load()])
  toast(text, { undo: true })
})
const moveTo = (p: Pick) => move({ action: 'name', ...p }, 'Moved')
async function closed(changed: boolean) { viewing.value = undefined; if (changed) await load() }
</script>

<template>
  <main class="page">
    <RouterLink to="/people">← People</RouterLink>
    <div v-if="!who" class="empty"><p>This person was removed or merged.</p></div>
    <template v-else>
      <div class="row head">
        <h1>{{ who.name }}</h1>
        <RouterLink class="btn primary" :to="`/photos?people=${id}`">Show {{ plural(who.photos, 'photo') }}</RouterLink>
        <button :aria-expanded="panel === 'rename'" @click="open('rename')">Rename</button>
        <button :aria-expanded="panel === 'merge'" @click="open('merge')">Merge</button>
        <button class="danger" :aria-expanded="panel === 'delete'" @click="open('delete')">Remove</button>
      </div>
      <form v-if="panel === 'rename'" class="row card" @submit.prevent="rename">
        <input v-model="name" aria-label="New name" maxlength="80" /><button class="primary" :disabled="!name.trim()">Save name</button>
      </form>
      <div v-if="panel === 'merge'" class="card">
        <p>Same person as someone else? All of {{ who.name }}'s faces move to the name you pick.</p>
        <PersonPicker focus :create="false" :exclude="[id]" placeholder="Merge into…" @pick="p => 'person_id' in p && remove(p.person_id)" />
      </div>
      <div v-if="panel === 'delete'" class="card">
        <p>Remove the name {{ who.name }}? Their {{ plural(who.faces, 'face') }} will go back to the label queue. No photos are deleted.</p>
        <button class="danger" @click="remove(null)">Remove name</button>
      </div>
      <div v-if="selected.size" class="card sticky">
        <div class="row"><strong>{{ selected.size }} selected</strong>
          <button @click="move({ action: 'new' }, `No longer tagged as ${who!.name}`)">Not {{ who.name }}</button>
          <button class="plain" @click="selected = new Set()">Cancel</button></div>
        <PersonPicker :exclude="[id]" placeholder="Move to…" @pick="moveTo" />
      </div>
      <p v-else class="soft">Tap any face that isn't {{ who.name }}.<template v-if="loose"> {{ plural(loose, 'more tag') }} without a face box.</template></p>
      <FaceGrid :faces="shown" :marked="selected" mode="select" @toggle="toggle" @open="f => (viewing = f)" />
    </template>
    <PhotoViewer v-if="viewing" :ids="[...new Set(faces.map(f => f.photo_id))]" :start="viewing.photo_id" :highlight="viewing.id" @close="closed" />
  </main>
</template>

<style scoped>
.head { margin: 12px 0; } .head h1 { margin-right: auto; overflow-wrap: anywhere; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px; margin-bottom: 14px; }
.card p { margin: 0 0 10px; }
.sticky { position: sticky; top: 62px; z-index: 3; display: grid; gap: 10px; }
</style>
