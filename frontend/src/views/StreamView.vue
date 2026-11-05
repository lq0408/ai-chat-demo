<template>
  <div class="stream-view">
    <h3>AI 流式对话</h3>

    <div ref="chatContainer" class="chat-box">
      <div v-for="(msg, idx) in messages" :key="idx" class="msg">
        <div class="msg-label">{{ msg.role === 'user' ? '用户' : 'AI' }}：</div>
        <div class="msg-content">{{ msg.content }}</div>
      </div>
      <div v-if="sending" class="stream-status">AI 正在生成…</div>
    </div>

    <div class="input-area">
      <el-input
        v-model="newMessage"
        placeholder="输入问题..."
        :disabled="sending"
        @keyup.enter.prevent="sendMessage"
      />
      <el-button type="primary" :loading="sending" :disabled="!newMessage.trim() || sending" @click="sendMessage">
        {{ sending ? '生成中...' : '发送' }}
      </el-button>
    </div>
  </div>
</template>

<script setup>
import { nextTick, ref } from 'vue'
import { chatStream } from '@/api/api'

const messages = ref([])
const newMessage = ref('')
const sending = ref(false)
const chatContainer = ref(null)

const scrollToBottom = async () => {
  await nextTick()
  const container = chatContainer.value
  if (container) container.scrollTop = container.scrollHeight
}

// 同时兼容本项目的 { content: "..." } SSE 数据和 OpenAI 风格 delta。
const appendSseBlock = (block, assistantMessage) => {
  const dataLines = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).replace(/^ /, ''))

  if (!dataLines.length) return false

  const data = dataLines.join('\n')
  if (data.trim() === '[DONE]') return true

  let text = data
  try {
    const parsed = JSON.parse(data)
    if (typeof parsed === 'string') {
      text = parsed
    } else {
      text =
        parsed.content ??
        parsed.delta ??
        parsed.choices?.[0]?.delta?.content ??
        parsed.choices?.[0]?.message?.content ??
        ''
    }
  } catch {
    // 兼容服务端直接发送纯文本 data: 内容
  }

  if (typeof text === 'string' && text.length) {
    assistantMessage.content += text
    return 'updated'
  }
  return false
}

const sendMessage = async () => {
  const question = newMessage.value.trim()
  if (!question || sending.value) return

  // 历史只包含本次提问之前的消息，避免把当前问题重复塞进 history。
  const history = messages.value.map(({ role, content }) => ({ role, content }))
  const userMessage = { role: 'user', content: question }

  // 先放入响应式数组，再从数组中取出 Vue 代理对象。
  // 后续流式追加内容必须修改代理对象，才能逐段触发视图更新。
  messages.value.push(userMessage, { role: 'assistant', content: '' })
  const assistantMessage = messages.value[messages.value.length - 1]
  newMessage.value = ''
  sending.value = true
  await scrollToBottom()

  let reader
  try {
    const res = await chatStream(question, history)
    if (!res.ok) {
      const detail = await res.text().catch(() => '')
      throw new Error(detail || `HTTP ${res.status}`)
    }
    if (!res.body) throw new Error('浏览器未提供可读取的流式响应')

    reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let finishedByEvent = false

    while (!finishedByEvent) {
      const { done, value } = await reader.read()
      if (done) break

      // fetch 的一个网络分片不一定对应一个完整 SSE 消息。
      buffer += decoder.decode(value, { stream: true })

      let separator
      while ((separator = /\r?\n\r?\n/.exec(buffer))) {
        const block = buffer.slice(0, separator.index)
        buffer = buffer.slice(separator.index + separator[0].length)
        const result = appendSseBlock(block, assistantMessage)
        if (result === true) {
          finishedByEvent = true
          break
        }
        if (result === 'updated') await scrollToBottom()
      }
    }

    // flush TextDecoder，并处理服务端结束时没有空行终止的最后一条消息。
    buffer += decoder.decode()
    if (buffer.trim()) {
      appendSseBlock(buffer, assistantMessage)
      await scrollToBottom()
    }

    if (!assistantMessage.content) {
      assistantMessage.content = '模型未返回内容。'
    }
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error)
    assistantMessage.content = assistantMessage.content
      ? `${assistantMessage.content}\n\n[流式连接中断：${reason}]`
      : `请求失败：${reason}`
  } finally {
    if (reader) {
      try {
        reader.releaseLock()
      } catch {
        // reader 可能已被浏览器释放
      }
    }
    sending.value = false
    await scrollToBottom()
  }
}
</script>

<style scoped>
.stream-view {
  max-width: 800px;
  margin: 20px auto;
  padding: 20px;
}
.chat-box {
  box-sizing: border-box;
  height: 440px;
  overflow-y: auto;
  margin-bottom: 16px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  padding: 16px;
  background: #fafafa;
}
.msg {
  margin-bottom: 16px;
  padding: 8px;
  border-radius: 8px;
}
.msg-label {
  font-weight: 600;
  margin-bottom: 4px;
}
.msg-content {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.7;
}
.stream-status {
  color: #909399;
  font-size: 13px;
  padding: 4px 8px;
}
.input-area {
  display: flex;
  gap: 8px;
  margin-top: 16px;
}
.input-area :deep(.el-input) {
  flex: 1;
}
</style>
