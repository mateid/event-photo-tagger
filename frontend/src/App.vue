<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { api, attempt, refresh, store, undo } from './api'

const pin = ref('')
const error = ref('')
const offline = ref('')

async function start() {
  offline.value = ''
  try { await refresh() } catch (e) { if (store.authed === null) offline.value = (e as Error).message }
}
async function login() {
  error.value = ''
  try {
    await api('/login', { pin: pin.value })
    await refresh()
  } catch (e) { error.value = (e as Error).message; pin.value = '' }
}
// Pick up the other person's progress.
const sync = () => { if (store.authed && !document.hidden) refresh().catch(() => {}) }
let timer = 0
onMounted(() => { attempt(start); timer = window.setInterval(sync, 20000); document.addEventListener('visibilitychange', sync) })
onUnmounted(() => { clearInterval(timer); document.removeEventListener('visibilitychange', sync) })
</script>

<template>
  <main v-if="offline" class="empty">
    <h1>Not connected</h1><p>{{ offline }}</p><button @click="start">Try again</button>
  </main>
  <form v-else-if="store.authed === false" class="login" @submit.prevent="login">
    <h1>Event photos</h1>
    <label for="pin">Enter the PIN shown on the host PC</label>
    <input id="pin" v-model="pin" autofocus autocomplete="current-password" type="password" :aria-describedby="error ? 'pin-error' : undefined" />
    <p v-if="error" id="pin-error" class="danger" role="alert">{{ error }}</p>
    <button class="primary" :disabled="!pin">Open photos</button>
  </form>
  <template v-else-if="store.authed">
    <header>
      <nav>
        <RouterLink to="/">Label</RouterLink>
        <RouterLink to="/photos">Photos</RouterLink>
        <RouterLink to="/people">People</RouterLink>
      </nav>
      <button class="plain" :disabled="!store.canUndo" @click="undo">Undo</button>
      <div class="bar" aria-hidden="true"><i :style="{ width: (store.total ? 100 - store.left / store.total * 100 : 100) + '%' }" /></div>
    </header>
    <RouterView />
  </template>
  <div v-if="store.toast" class="toast" :class="{ error: store.toast.error }" role="status">
    {{ store.toast.text }} <button v-if="store.toast.undo" @click="undo">Undo</button>
  </div>
</template>

<style scoped>
header { position: sticky; top: 0; z-index: 5; display: flex; justify-content: space-between; padding: 6px 12px; background: var(--card); }
nav { display: flex; gap: 4px; }
nav a { padding: 10px 14px; border-radius: 8px; color: var(--soft); text-decoration: none; }
nav a.router-link-active { color: var(--ink); background: var(--tint); font-weight: 600; }
.bar { position: absolute; inset: auto 0 0; height: 3px; background: var(--line); }
.bar i { display: block; height: 100%; background: var(--accent); transition: width .3s; }
.login { max-width: 340px; margin: 16vh auto 0; padding: 0 20px; display: grid; gap: 12px; }
.login p { margin: 0; }
.login input { font-size: 1.4rem; letter-spacing: .2em; }
.toast { position: fixed; z-index: 30; left: 50%; bottom: max(20px, env(safe-area-inset-bottom)); transform: translateX(-50%);
  background: #2b2622; color: #fff; border-radius: 10px; padding: 8px 8px 8px 16px; min-height: 52px; display: flex; align-items: center; gap: 12px;
  width: max-content; max-width: calc(100vw - 24px); box-shadow: 0 6px 24px #0006; padding-right: 16px; }
.toast button { background: none; color: #f0b08c; border-color: #fff4; }
.toast.error { background: #85201f; }
</style>
