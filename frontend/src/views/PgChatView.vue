<template>
  <el-container class="chat-view">
    <!-- 左侧：会话列表 -->
    <el-aside class="session-list">
      <div class="list-title">会话列表</div>
      <el-button
        @click="createNewSession"
        type="primary"
        size="small"
        style="width: 100%; margin-bottom: 16px;"
      >
        新建会话
      </el-button>
      <el-divider />
      <el-menu
        :default-active="currentSession ? String(currentSession.session_id) : ''"
      >
        <el-menu-item
          v-for="s in sessions"
          :key="s.session_id"
          :index="String(s.session_id)"
          @click="selectSession(s)"
        >
          <div class="session-item">
            <span class="session-title">{{ s.title }}</span>
            <span class="session-time">{{ formatTime(s.updated_at) }}</span>
          </div>
          <div class="session-item">
            <el-button
              @click="deleteSession(s.session_id)"
              style="width: 100%; margin-bottom: 16px;"
            >
              删除
            </el-button>
          </div>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <!-- 右侧：聊天区 -->
    <el-container>
      <el-header class="chat-header">
        <span v-if="currentSession">{{ currentSession.title }}</span>
        <span v-else class="text-muted">请选择或新建会话</span>
      </el-header>

      <el-main class="chat-main">
        <div v-if="!currentSession" class="empty">
          请在左侧选择或新建一个会话
        </div>

        <el-scrollbar v-else wrap-class="msg-wrap">
          <div
            v-for="(m, idx) in messages"
            :key="idx"
            class="msg"
            :class="m.role"
          >
            <el-avatar size="small" :class="m.role === 'user' ? 'avatar-user' : 'avatar-ai'">
              {{ m.role === 'user' ? '我' : 'AI' }}
            </el-avatar>
            <div class="bubble">
              <div class="msg-role">{{ m.role === 'user' ? '用户' : '助手' }}</div>
              <div class="msg-text">{{ m.content }}</div>
              <div
                v-if="m.role === 'assistant' && m.sources && m.sources.length"
                class="sources"
              >
                <div class="src-title">引用来源：</div>
                <div
                  v-for="(src, si) in m.sources"
                  :key="si"
                  class="src-item"
                >
                  [[片段{{ src.chunk_index }}]] {{ src.content.slice(0, 80) }}…
                  （相似度 {{ src.score }}）
                </div>
              </div>
            </div>
          </div>
        </el-scrollbar>
      </el-main>

      <el-footer class="chat-footer">
        <el-input
          v-model="inputText"
          placeholder="输入你的问题…"
          @keyup.enter="handleSend"
          style="width: 68%"
        />
        <el-button
          @click="handleSend"
          :disabled="loading || !currentSession"
        >
          发送
        </el-button>
        <span v-if="loading" class="loading">正在生成…</span>
      </el-footer>
    </el-container>
  </el-container>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import {
  createSession,
  listSessions,
  listMessages,
  delSession,
  ragAsk,
} from '@/api/api-v1'

const sessions = ref([])
const currentSession = ref(null)
const messages = ref([])
const inputText = ref('')
const loading = ref(false)

const formatTime = (ts) => {
  if (!ts) return ''
  return new Date(ts).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const loadSessions = async () => {
  try {
    sessions.value = await listSessions()

    if (sessions.value.length === 0) {
      await createNewSession()
      return
    }

    await selectSession(sessions.value[0])
  } catch (e) {
    console.error('初始化会话失败', e)
  }
}

const selectSession = async (s) => {
  currentSession.value = s
  await loadMessages(s.session_id)
}

const deleteSession = async (sid) =>{
  await delSession(sid)
  loadSessions()
}

const loadMessages = async (sessionId) => {
  messages.value = []
  try {
    const data = await listMessages(sessionId)
    // 防止快速切换会话时，较早发出的请求覆盖当前会话消息。
    if (currentSession.value?.session_id === sessionId) {
      messages.value = data || []
    }
  } catch (e) {
    console.error('加载历史消息失败', e)
  }
}

const handleSend = async () => {
  const text = inputText.value.trim()
  if (!text || !currentSession.value || loading.value) return

  const sessionId = currentSession.value.session_id
  inputText.value = ''
  loading.value = true

  // 1. 先加入用户气泡（乐观更新）
  const userMsg = { role: 'user', content: text, sources: null }
  messages.value.push(userMsg)

  // 后端 /rag/ask 统一保存用户问题和 AI 回答，避免前后端重复写入。
  try {
    const result = await ragAsk(text, sessionId, 5)
    if (currentSession.value?.session_id === sessionId) {
      messages.value.push({
        role: 'assistant',
        content: result.answer,
        sources: result.sources || [],
      })
    }
  } catch (e) {
    if (currentSession.value?.session_id === sessionId) {
      messages.value.push({
        role: 'assistant',
        content: '服务错误：' + e.message,
        sources: null,
      })
    }
  } finally {
    loading.value = false
  }
}

const createNewSession = async () => {
  try {
    const sess = await createSession('新对话')
    sessions.value.unshift(sess)
    currentSession.value = sess
    messages.value = []
  } catch (e) {
    console.error('新建会话失败', e)
  }
}

onMounted(() => {
  loadSessions()
})
</script>

<style scoped>
.chat-view {
  height: 100vh;
  display: flex;
}
.session-list {
  width: 260px;
  border-right: 1px solid #dcdfe6;
  background: #f5f7fa;
  display: flex;
  flex-direction: column;
}
.list-title {
  padding: 16px;
  font-weight: 600;
  font-size: 16px;
  color: #303133;
}
.session-list :deep(.el-menu-item) {
  height: auto;
  min-height: 56px;
  line-height: 1.4;
  padding: 10px 16px;
}
.session-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  min-width: 0;
}
.session-list :deep(.el-menu-item.is-active) {
  background: #e6f3ff;
  color: #409eff;
}
.session-title {
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.session-time {
  font-size: 11px;
  color: #909399;
}

.chat-main {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 120px);
}
.chat-header {
  height: 48px;
  line-height: 48px;
  padding: 0 20px;
  border-bottom: 1px solid #dcdfe6;
  font-size: 16px;
  font-weight: 600;
}
.text-muted {
  color: #909399;
}
.empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 200px;
  color: #909399;
}
.msg-wrap {
  flex: 1;
  overflow: auto;
}
.msg {
  display: flex;
  gap: 10px;
  padding: 12px 16px;
  border-bottom: 1px solid #f0f0f0;
}
.msg.user { justify-content: flex-end; }
.msg.assistant { justify-content: flex-start; }
.bubble {
  max-width: 70%;
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.5;
}
.msg.user .bubble {
  background: #e6f3ff;
  color: #1f2d3d;
  margin-right: auto;
}
.msg.assistant .bubble {
  background: #ffffff;
  border: 1px solid #dcdfe6;
  color: #1f2d3d;
  margin-left: auto;
}
.msg-role {
  font-size: 11px;
  color: #909399;
  margin-bottom: 4px;
}
.msg-text {
  word-break: break-all;
}
.sources {
  margin-top: 8px;
  padding: 8px 10px;
  background: #fdf6ec;
  border: 1px dashed #faad14;
  border-radius: 6px;
  font-size: 12px;
}
.src-title {
  font-weight: 600;
  color: #906d00;
  margin-bottom: 4px;
}
.src-item {
  margin-bottom: 4px;
  white-space: pre-wrap;
}
.chat-footer {
  height: 64px;
  padding: 12px 20px;
  border-top: 1px solid #dcdfe6;
  display: flex;
  align-items: center;
  gap: 12px;
}
.loading {
  font-size: 12px;
  color: #909399;
}
</style>