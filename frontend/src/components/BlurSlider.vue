<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, attempt, img, plural, refresh, toast } from '../api'

const emit = defineEmits<{ saved: []; close: [] }>()
const MAX = 0.4
const faces = ref<[id: number, clarity: number, unlabeled: boolean][]>([]) // blurriest first
const cutoff = ref(0)
const ready = ref(false)

const split = computed(() => {
  const i = faces.value.findIndex(f => f[1] >= cutoff.value)
  return i < 0 ? faces.value.length : i
})
const skipped = computed(() => faces.value.slice(Math.max(0, split.value - 8), split.value))
const kept = computed(() => faces.value.slice(split.value, split.value + 8))
const count = computed(() => faces.value.slice(0, split.value).filter(f => f[2]).length)
const unlabeled = computed(() => faces.value.filter(f => f[2]).length)

onMounted(() => attempt(async () => {
  const r = await api('/blur')
  faces.value = r.faces
  cutoff.value = r.cutoff
  ready.value = true
}))
const save = () => attempt(async () => {
  await api('/blur', { cutoff: cutoff.value })
  await refresh()
  emit('saved')
  toast('Blur limit saved')
})
</script>

<template>
  <section v-if="ready" class="panel" aria-label="Blur limit">
    <label for="blur"><strong>How blurry is too blurry?</strong></label>
    <input id="blur" v-model.number="cutoff" type="range" min="0" :max="MAX" step="0.005"
      :aria-valuetext="`Skips ${count} of ${unlabeled} unlabeled faces`" @change="save" />
    <div class="ends soft"><span>Ask about every face</span><span>Only crisp faces</span></div>
    <p>Skips <strong>{{ count }}</strong> of {{ plural(unlabeled, 'unlabeled face') }}. Saved names don't change.</p>
    <div class="sides">
      <div><h2>Just too blurry</h2><div class="strip out">
        <img v-for="f in skipped" :key="f[0]" :src="img('face', f[0])" alt="" /><span v-if="!skipped.length" class="soft">None</span></div></div>
      <div><h2>Just clear enough</h2><div class="strip">
        <img v-for="f in kept" :key="f[0]" :src="img('face', f[0])" alt="" /><span v-if="!kept.length" class="soft">None</span></div></div>
    </div>
    <div class="row"><button class="primary" @click="$emit('close')">Done</button><span class="soft">Applies to everyone using the app.</span></div>
  </section>
</template>

<style scoped>
.panel { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 16px; margin-bottom: 20px; display: grid; gap: 10px; }
input { width: 100%; padding: 0; border: 0; background: none; accent-color: var(--accent); cursor: pointer; }
p { margin: 0; }
h2 { font-size: 1rem; margin-bottom: 6px; }
.ends { display: flex; justify-content: space-between; font-size: .9rem; margin-top: -8px; }
.sides { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; align-content: start; }
.strip img { width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: 6px; background: var(--line); }
@media (max-width: 600px) { .sides { gap: 12px; } .strip { grid-template-columns: repeat(3, minmax(0, 1fr)); } .strip img:nth-child(n+7) { display: none; } }
</style>
