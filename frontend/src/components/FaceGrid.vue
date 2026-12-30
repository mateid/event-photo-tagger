<script setup lang="ts">
import { img } from '../api'
defineProps<{ faces: { id: number; photo_id: number }[]; marked: Set<number>; mode: 'exclude' | 'select' }>()
defineEmits<{ toggle: [number]; open: [{ id: number; photo_id: number }] }>()
</script>

<template>
  <div class="faces" :class="[mode, { few: faces.length < 5 }]">
    <div v-for="(f, i) in faces" :key="f.id" class="face" :class="{ marked: marked.has(f.id) }">
      <button type="button" :aria-pressed="marked.has(f.id)" :aria-label="`Face ${i + 1}: ${mode === 'exclude' ? 'leave out' : 'select'}`" @click="$emit('toggle', f.id)">
        <img :src="img('face', f.id)" loading="lazy" alt="" />
        <span v-if="marked.has(f.id)" class="mark">{{ mode === 'exclude' ? '✕' : '✓' }}</span>
      </button>
      <button type="button" class="open" :aria-label="`Show photo for face ${i + 1}`" title="Show photo" @click="$emit('open', f)">⤢</button>
    </div>
  </div>
</template>

<style scoped>
.few { grid-template-columns: repeat(auto-fill, minmax(min(200px, 44%), 220px)); }
.mark { position: absolute; top: 6px; left: 6px; width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center;
  background: var(--accent); color: var(--accent-ink); font-weight: 700; }
.exclude .marked img { opacity: .25; filter: grayscale(1); }
.select .marked > button:first-child { outline: 4px solid var(--accent); outline-offset: -4px; }
.select .marked img { opacity: .75; }
</style>
