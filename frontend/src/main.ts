import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import './style.css'
import LabelView from './views/LabelView.vue'
import PeopleView from './views/PeopleView.vue'
import PersonView from './views/PersonView.vue'
import PhotosView from './views/PhotosView.vue'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', component: LabelView },
    { path: '/photos', component: PhotosView },
    { path: '/people', component: PeopleView },
    { path: '/people/:id', component: PersonView, props: r => ({ id: Number(r.params.id) }) },
    { path: '/:rest(.*)', redirect: '/' },
  ],
})
createApp(App).use(router).mount('#app')
