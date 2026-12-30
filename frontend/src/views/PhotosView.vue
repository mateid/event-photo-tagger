<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, attempt, img, person, plural, store, type Photo } from '../api'
import PersonPicker from '../components/PersonPicker.vue'
import PhotoViewer from '../components/PhotoViewer.vue'

// Filters live in the URL, so a search can be bookmarked or sent to someone.
const route = useRoute(), router = useRouter()
const people = computed(() => String(route.query.people ?? '').split(',').filter(Boolean).map(Number))
const mode = computed(() => (route.query.mode === 'any' ? 'any' : 'all'))
const folder = computed(() => String(route.query.folder ?? ''))
const untagged = computed(() => route.query.untagged === '1')
const set = (q: object) => router.replace({ query: { ...route.query, ...q } })
const setPeople = (ids: number[]) => set({ people: ids.length ? ids.join(',') : undefined, untagged: undefined })

const query = computed(() => new URLSearchParams({
  people: people.value.join(','), mode: mode.value, folder: folder.value, untagged: String(untagged.value) }).toString())
const photos = ref<Photo[]>()
const viewing = ref<number>()
async function load() {
  const q = query.value
  const r = await attempt(() => api<Photo[]>('/photos?' + q))
  if (r && q === query.value) photos.value = r
}
watch([query, () => store.revision], () => { if (route.path === '/photos' && !viewing.value) load() }, { immediate: true })
function closed(changed: boolean) { viewing.value = undefined; if (changed) load() }
</script>

<template>
  <main class="page">
    <h1>Find photos</h1>
    <div class="filters">
      <div v-if="people.length" class="row">
        <button v-for="id in people" :key="id" class="chip" :aria-label="`Remove ${person(id)?.name}`" @click="setPeople(people.filter(p => p !== id))">
          <img v-if="person(id)?.cover" class="avatar" :src="img('face', person(id)!.cover!)" alt="" />{{ person(id)?.name ?? 'Removed person' }} ✕
        </button>
        <select v-if="people.length > 1" aria-label="Match" :value="mode" @change="set({ mode: ($event.target as HTMLSelectElement).value })">
          <option value="all">All of them together</option><option value="any">Any of them</option>
        </select>
      </div>
      <PersonPicker :create="false" :exclude="people" :placeholder="people.length ? 'Add another person' : 'Search by name'"
        @pick="p => 'person_id' in p && setPeople([...people, p.person_id])" />
      <div class="row">
        <select aria-label="Folder" :value="folder" @change="set({ folder: ($event.target as HTMLSelectElement).value || undefined })">
          <option value="">All folders</option><option v-for="f in store.folders" :key="f" :value="f">{{ f.replace(/_/g, ' ') || 'Top folder' }}</option>
        </select>
        <label v-if="!people.length" class="row"><input type="checkbox" :checked="untagged" @change="set({ untagged: untagged ? undefined : '1' })" /> Nobody tagged</label>
      </div>
    </div>
    <template v-if="photos">
      <div class="row count">
        <h2>{{ plural(photos.length, 'photo') }}</h2>
        <a v-if="photos.length" class="btn" :href="'/api/zip?' + query">Download all as zip</a>
      </div>
      <p v-if="!photos.length" class="empty soft">No photos match. {{ people.length > 1 && mode === 'all' ? 'Try “Any of them”.' : 'Try fewer filters.' }}</p>
      <div class="grid">
        <button v-for="p in photos" :key="p.id" :style="{ '--r': p.width / p.height }" :aria-label="p.name" @click="viewing = p.id">
          <img :src="img('thumb', p.id)" loading="lazy" alt="" />
        </button>
      </div>
    </template>
    <PhotoViewer v-if="viewing" :ids="photos!.map(p => p.id)" :start="viewing" @close="closed" />
  </main>
</template>

<style scoped>
.filters { display: grid; gap: 12px; margin: 16px 0 24px; }
.chip { border-radius: 24px; padding: 0 14px 0 4px; background: var(--tint); }
.chip .avatar { width: 34px; height: 34px; }
input[type=checkbox] { min-height: 0; width: 20px; height: 20px; accent-color: var(--accent); }
label { min-height: 44px; }
.count { justify-content: space-between; margin-bottom: 12px; }
.grid { --h: 200px; display: flex; flex-wrap: wrap; gap: 6px; }
.grid::after { content: ''; flex: 1000 0 0; }
.grid button { padding: 0; border: 0; border-radius: 4px; overflow: hidden; height: auto; background: var(--line);
  flex: var(--r) 1 calc(var(--h) * var(--r)); aspect-ratio: var(--r); max-width: calc(var(--h) * var(--r) * 1.6); }
.grid img { width: 100%; height: 100%; object-fit: cover; display: block; }
@media (max-width: 600px) { .grid { --h: 120px; } }
</style>
