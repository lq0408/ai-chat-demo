<template>
  <div class="chat-view">
    <h3>AI 对话助手</h3>

    <el-card class="chat-box">
      <div v-for="(msg, idx) in messages" :key="idx" class="msg">
        <div class="msg-label">{{ msg.role === 'user' ? '用户' : 'AI' }}:</div>
        <div class="msg-content">{{ msg.content }}</div>
      </div>
    </el-card>

    <div class="input-area">
      <el-input
        v-model="newMessage"
        placeholder="输入问题..."
        @keyup.enter="sendMessage"
      ></el-input>
      <el-button @click="sendMessage" :disabled="sending">
        {{ sending ? '发送中...' : '发送' }}
      </el-button>
    </div>

    <div v-if="sources.length" class="sources">
      <h4>引用来源：</h4>
      <div v-for="(src, idx) in sources" :key="idx" class="source-item">
        <strong>{{ src.doc_id }}#chunk{{ src.chunk_index }}</strong>
        <span class="score">(score: {{ src.score.toFixed(3) }})</span>
        <div class="source-content">{{ src.content }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { chatRag } from '@/api/api'

const messages = ref([])
const newMessage = ref('')
const sending = ref(false)
const sources = ref([])

const sendMessage = async () => {
  const question = newMessage.value.trim()
  if (!question || sending.value) return

  const history = messages.value.map(({ role, content }) => ({ role, content }))
  messages.value.push({ role: 'user', content: question })
  sending.value = true
  sources.value = []

  try {
    const res = await chatRag(question, history)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    messages.value.push({ role: 'assistant', content: data.answer || '模型未返回答案' })
    sources.value = Array.isArray(data.sources) ? data.sources : []
    newMessage.value = ''
  } catch (e) {
    messages.value.push({ role: 'assistant', content: `请求失败：${e.message}` })
  } finally {
    sending.value = false
  }
}
</script>

<style scoped>
.chat-view {
  max-width: 800px;
  margin: 20px auto;
  padding: 20px;
}
.chat-box {
  height: 400px;
  overflow-y: auto;
  margin-bottom: 16px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  padding: 12px;
  background: #fafafa;
}
.msg {
  margin-bottom: 16px;
  padding: 8px;
  border-radius: 8px;
}
.msg-content {
  margin-top: 4px;
  white-space: pre-wrap;
}
.input-area {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}
.sources {
  margin-top: 16px;
  padding: 12px;
  background: #f5f5f5;
  border-radius: 8px;
}
.source-item {
  margin-bottom: 8px;
  font-size: 13px;
  border-bottom: 1px solid #eee;
  padding-bottom: 8px;
}
.source-item:last-child {
  margin-bottom: 0;
  border-bottom: none;
}
.score {
  color: #999;
  font-size: 12px;
  margin-left: 8px;
}
.source-content {
  margin-top: 4px;
  font-size: 12px;
  color: #666;
}
</style>