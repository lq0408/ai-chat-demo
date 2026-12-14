import { createRouter, createWebHistory } from 'vue-router'
import ExtractView from '../views/ExtractView.vue'
import PgKnowledgeView from '../views/PgKnowledgeView.vue'
import BusinessView from '../views/BusinessView.vue'
import StreamView from '../views/StreamView.vue'
import PgChatView from '../views/PgChatView.vue'
import AnalysisView from '../views/AnalysisView.vue'
import AgentWorkbenchView from '../views/AgentWorkbenchView.vue'

const routes = [
  { path: '/', redirect: '/stream' },
  { path: '/chat', name: 'Chat', component: PgChatView },
  { path: '/knowledge', name: 'Knowledge', component: PgKnowledgeView },
  { path: '/extract', name: 'Extract', component: ExtractView },
  { path: '/business', name: 'Business', component: BusinessView },
  { path: '/stream', name: 'Stream', component: StreamView },
  { path: '/analysis', name: 'Analysis', component: AnalysisView },
  { path: '/agent', name: 'AgentWorkbench', component: AgentWorkbenchView },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router