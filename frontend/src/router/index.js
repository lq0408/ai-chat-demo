import { createRouter, createWebHistory } from 'vue-router'
import ChatView from '../views/ChatView.vue'
import KnowledgeView from '../views/KnowledgeView.vue'
import ExtractView from '../views/ExtractView.vue'
import BusinessView from '../views/BusinessView.vue'
import StreamView from '../views/StreamView.vue'

const routes = [
  { path: '/', redirect: '/stream' },
  { path: '/chat', name: 'Chat', component: ChatView },
  { path: '/knowledge', name: 'Knowledge', component: KnowledgeView },
  { path: '/extract', name: 'Extract', component: ExtractView },
  { path: '/business', name: 'Business', component: BusinessView },
  { path: '/stream', name: 'Stream', component: StreamView },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router