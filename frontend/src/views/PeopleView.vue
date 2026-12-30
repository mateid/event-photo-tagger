<script setup lang="ts">
import { img, plural, store } from '../api'
</script>

<template>
  <main class="page">
    <h1>People</h1>
    <div v-if="!store.people.length" class="empty"><p>Nobody has been named yet.</p><RouterLink class="btn primary" to="/">Start labeling</RouterLink></div>
    <div v-else class="grid">
      <RouterLink v-for="p in store.people" :key="p.id" :to="`/people/${p.id}`">
        <img v-if="p.cover" :src="img('face', p.cover)" loading="lazy" alt="" /><i v-else />
        <strong>{{ p.name }}</strong><span class="soft">{{ plural(p.photos, 'photo') }}</span>
      </RouterLink>
    </div>
  </main>
</template>

<style scoped>
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 24px 16px; margin-top: 20px; }
.grid a { display: grid; justify-items: center; text-align: center; color: inherit; text-decoration: none; overflow-wrap: anywhere; border-radius: 8px; }
.grid img, .grid i { width: 112px; height: 112px; border-radius: 50%; object-fit: cover; background: var(--line); margin-bottom: 8px; }
</style>
