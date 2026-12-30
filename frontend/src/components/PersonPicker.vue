<script setup lang="ts">
import { computed, nextTick, onMounted, ref, useId, watch } from 'vue'
import { img, store, type Pick } from '../api'

const props = withDefaults(defineProps<{
  placeholder?: string; exclude?: number[]; create?: boolean; focus?: boolean; disabled?: boolean
}>(), { placeholder: 'Type a name', exclude: () => [], create: true, focus: false })
const emit = defineEmits<{ pick: [Pick] }>()

const query = ref('')
const at = ref(0)
const input = ref<HTMLInputElement>()
const uid = useId()

const fold = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim().replace(/\s+/g, ' ')
const options = computed(() => {
  const q = fold(query.value)
  const pool = store.people.filter(p => !props.exclude.includes(p.id))
  const hit = pool.filter(p => !q || fold(p.name).split(/[\s-]/).some(w => w.startsWith(q)) || fold(p.name).includes(q))
  if (q) hit.sort((a, b) => Number(fold(b.name).startsWith(q)) - Number(fold(a.name).startsWith(q)))
  const list: { key: string; label: string; cover: number | null; pick: Pick }[] =
    hit.slice(0, q ? 6 : 10).map(p => ({ key: String(p.id), label: p.name, cover: p.cover, pick: { person_id: p.id } }))
  if (q && props.create && !store.people.some(p => fold(p.name) === q))
    list.push({ key: 'new', label: `Add “${query.value.trim()}”`, cover: null, pick: { name: query.value.trim() } })
  return list
})
watch(query, () => (at.value = 0))

function choose(i: number) {
  const o = options.value[i]
  if (!o || props.disabled) return
  query.value = ''
  emit('pick', o.pick)
}
function key(e: KeyboardEvent) {
  const n = options.value.length
  if (e.key === 'ArrowDown' && n) at.value = (at.value + 1) % n
  else if (e.key === 'ArrowUp' && n) at.value = (at.value + n - 1) % n
  else if (e.key === 'Enter') { if (query.value.trim() && !e.isComposing) choose(at.value) }
  else return
  e.preventDefault()
}
const focusInput = () => nextTick(() => input.value?.focus({ preventScroll: true }))
// Don't pop up the on-screen keyboard on phones.
onMounted(() => { if (props.focus && matchMedia('(hover: hover)').matches) focusInput() })
defineExpose({ focus: focusInput })
</script>

<template>
  <div class="picker">
    <input ref="input" v-model="query" :placeholder="placeholder" :aria-label="placeholder" role="combobox" aria-expanded="true"
      :aria-controls="uid" :aria-activedescendant="query && options.length ? uid + at : undefined"
      autocomplete="off" autocapitalize="words" spellcheck="false" enterkeyhint="done" @keydown="key" />
    <div :id="uid" class="options" role="listbox">
      <button v-for="(o, i) in options" :id="uid + i" :key="o.key" type="button" role="option" :aria-selected="!!query && i === at"
        :class="{ on: query && i === at }" :disabled="disabled" @click="choose(i)">
        <img v-if="o.cover" class="avatar" :src="img('face', o.cover)" alt="" />{{ o.label }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.picker { display: grid; gap: 8px; min-width: 0; }
input { width: 100%; max-width: 420px; font-size: 1.1rem; }
.options { display: flex; flex-wrap: wrap; gap: 6px; }
.options button { border-radius: 24px; padding: 0 14px 0 4px; min-height: 44px; }
.options button:not(:has(img)) { padding-left: 14px; }
.options .avatar { width: 34px; height: 34px; }
.on { background: var(--tint); border-color: var(--accent); }
</style>
