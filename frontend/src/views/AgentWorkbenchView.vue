<template>
  <div class="workbench">
    <el-card class="header-card" shadow="never">
      <div class="header-row">
        <div>
          <h2 class="title">多 Agent 智能工作台（LangGraph + MCP + HITL + SSE）</h2>
          <p class="subtitle">
            统一入口自动路由至知识库 RAG / 业务客服（MCP） / 数据分析；实时推送节点进度，高危下单自动暂停等待人工审批。
          </p>
        </div>
        <el-button size="small" @click="clearMessages">清空对话</el-button>
      </div>

      <div class="quick-bar">
        <span class="quick-label">快捷体验：</span>
        <el-button
          v-for="sample in quickSamples"
          :key="sample.label"
          size="small"
          plain
          type="primary"
          :disabled="loading"
          @click="sendMessage(sample.text)"
        >
          {{ sample.label }}
        </el-button>
      </div>
    </el-card>

    <div class="chat-list">
      <div v-if="messages.length === 0" class="empty-tip">
        输入任意业务问题，或点击上方「快捷体验」按钮，实时观察节点执行进度、路由决策与高危操作人工审批。
      </div>

      <el-card
        v-for="msg in messages"
        :key="msg.id"
        class="msg-card"
        :class="msg.role === 'user' ? 'user-card' : 'assistant-card'"
        shadow="never"
      >
        <div class="msg-header">
          <el-tag :type="msg.role === 'user' ? 'info' : 'primary'" size="small">
            {{ msg.role === 'user' ? '用户' : 'Multi-Agent' }}
          </el-tag>
          <el-tag v-if="msg.route" type="success" size="small" effect="plain">
            路由：{{ routeLabel(msg.route) }}
          </el-tag>
          <el-tag v-if="msg.status === 'running'" type="info" size="small">
            执行中...
          </el-tag>
          <el-tag v-if="msg.status === 'waiting_approval'" type="warning" size="small">
            等待人工审批
          </el-tag>
        </div>

        <!-- SSE 实时节点进度条 -->
        <div v-if="msg.progress && msg.progress.length > 0" class="progress-steps">
          <el-tag
            v-for="(stepText, idx) in msg.progress"
            :key="idx"
            size="small"
            type="info"
            effect="plain"
          >
            ✓ {{ stepText }}
          </el-tag>
        </div>

        <div class="msg-body">{{ msg.content }}</div>

        <!-- HITL 高危操作人工审批卡片 -->
        <el-alert
          v-if="msg.status === 'waiting_approval' && msg.pendingAction"
          title="高危写操作风控拦截：请人工确认是否继续执行"
          type="warning"
          :closable="false"
          show-icon
          class="approval-box"
        >
          <div class="approval-detail">
            <div><strong>待执行动作：</strong>{{ msg.pendingAction.action }}</div>
            <div><strong>商品名称：</strong>{{ msg.pendingAction.product_name }}</div>
            <div><strong>购买数量：</strong>{{ msg.pendingAction.quantity }}</div>
            <div><strong>拦截原因：</strong>{{ msg.pendingAction.reason }}</div>
          </div>

          <el-input
            v-model="msg.comment"
            size="small"
            placeholder="可选：填写审批意见（如：同意采购 / 数量超预算）"
            :disabled="msg.approvalHandled || loading"
            class="approval-input"
          />

          <div class="approval-actions">
            <el-button
              type="success"
              size="small"
              :disabled="msg.approvalHandled || loading"
              @click="handleApproval(msg, true)"
            >
              批准执行
            </el-button>
            <el-button
              type="danger"
              size="small"
              :disabled="msg.approvalHandled || loading"
              @click="handleApproval(msg, false)"
            >
              拒绝取消
            </el-button>
            <span v-if="msg.approvalHandled" class="handled-tip">已提交审批决策</span>
          </div>
        </el-alert>

        <!-- 执行轨迹（Trace）折叠面板 -->
        <el-collapse v-if="msg.trace && msg.trace.length > 0" class="trace-collapse">
          <el-collapse-item :title="`查看执行轨迹（共 ${msg.trace.length} 个节点）`" name="trace">
            <pre class="trace-json">{{ JSON.stringify(msg.trace, null, 2) }}</pre>
          </el-collapse-item>
        </el-collapse>
      </el-card>
    </div>

    <div class="input-bar">
      <el-input
        v-model="inputText"
        placeholder="试试输入：查一下显示器库存 / 帮我买 1 台显示器 / 退换货政策是什么"
        :disabled="loading"
        @keyup.enter="sendMessage()"
      />
      <el-button type="primary" :loading="loading" @click="sendMessage()">发送</el-button>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { resumeAgent, runAgentStream } from '../api/api'

const inputText = ref('')
const loading = ref(false)
const messages = ref([])

const quickSamples = [
  { label: '查库存（只读直通）', text: '帮我查一下显示器现在还有多少库存' },
  { label: '买 1 台显示器（触发 HITL 审批）', text: '帮我买 1 台显示器' },
  { label: '查知识库（RAG 路由）', text: '你们的退换货政策是什么？' },
  { label: '打招呼（通用路由）', text: '你好，介绍一下你能做什么' },
  { label: '并行子 Agent（查库存 + 查政策）', text: '帮我查一下显示器还有多少库存，同时告诉我公司的退换货政策是什么' },
]

const routeLabel = (route) => {
  const map = {
    rag: '知识库专家 (RAG)',
    business: '业务客服专家 (MCP)',
    analysis: '数据分析专家 (Code)',
    general: '通用对话',
    multi: '并行子 Agent 协同',
  }
  return map[route] || route
}

const clearMessages = () => {
  messages.value = []
}

const sendMessage = async (presetText = null) => {
  const text = (presetText ?? inputText.value).trim()
  if (!text || loading.value) return

  inputText.value = ''
  messages.value.push({
    id: `${Date.now()}-u`,
    role: 'user',
    content: text,
  })

  // 先插入运行中占位消息，随 SSE 事件实时刷新
  messages.value.push({
    id: `${Date.now()}-a`,
    role: 'assistant',
    content: '正在调度 Multi-Agent 处理中...',
    route: '',
    status: 'running',
    threadId: '',
    pendingAction: null,
    trace: [],
    progress: [],
    comment: '',
    approvalHandled: false,
  })
  const reactiveMsg = messages.value[messages.value.length - 1]

  loading.value = true
  try {
    await runAgentStream(text, (ev) => {
      if (ev.type === 'start') {
        reactiveMsg.threadId = ev.thread_id
      } else if (ev.type === 'node_done') {
        if (ev.route) reactiveMsg.route = ev.route
        reactiveMsg.progress.push(ev.label)
      } else if (ev.type === 'interrupt') {
        reactiveMsg.status = 'waiting_approval'
        reactiveMsg.route = ev.route || reactiveMsg.route
        reactiveMsg.content = ev.message
        reactiveMsg.pendingAction = ev.pending_action
        reactiveMsg.trace = ev.trace || []
      } else if (ev.type === 'final') {
        reactiveMsg.status = 'completed'
        reactiveMsg.route = ev.route || reactiveMsg.route
        reactiveMsg.content = ev.answer
        reactiveMsg.trace = ev.trace || []
      } else if (ev.type === 'error') {
        reactiveMsg.status = 'error'
        reactiveMsg.content = ev.message
      }
    })
  } catch (err) {
    reactiveMsg.status = 'error'
    reactiveMsg.content = `请求失败：${err.message}`
    ElMessage.error(`请求失败：${err.message}`)
  } finally {
    loading.value = false
  }
}

const handleApproval = async (msg, approved) => {
  if (msg.approvalHandled || loading.value) return
  loading.value = true
  try {
    const res = await resumeAgent(msg.threadId, approved, msg.comment || '')
    msg.approvalHandled = true
    messages.value.push({
      id: `${Date.now()}-r`,
      role: 'assistant',
      content: res.answer,
      route: res.route || msg.route,
      status: res.status,
      threadId: res.thread_id,
      pendingAction: null,
      trace: res.trace || [],
      progress: [],
    })
  } catch (err) {
    ElMessage.error(`提交审批失败：${err.message}`)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.workbench {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 960px;
  margin: 0 auto;
}
.header-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.title {
  margin: 0 0 4px 0;
  font-size: 18px;
}
.subtitle {
  margin: 0;
  font-size: 13px;
  color: #606266;
}
.quick-bar {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.quick-label {
  font-size: 13px;
  color: #606266;
}
.chat-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 360px;
}
.empty-tip {
  text-align: center;
  color: #909399;
  padding: 48px 16px;
  border: 1px dashed #dcdfe6;
  border-radius: 6px;
}
.user-card {
  background-color: #f5f7fa;
}
.msg-header {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}
.progress-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}
.msg-body {
  white-space: pre-wrap;
  line-height: 1.6;
}
.approval-box {
  margin-top: 12px;
}
.approval-detail {
  margin: 6px 0;
  font-size: 13px;
  line-height: 1.7;
}
.approval-input {
  margin: 8px 0;
}
.approval-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.handled-tip {
  font-size: 12px;
  color: #909399;
}
.trace-collapse {
  margin-top: 10px;
}
.trace-json {
  margin: 0;
  font-size: 12px;
  background: #f5f7fa;
  padding: 10px;
  border-radius: 4px;
  overflow-x: auto;
}
.input-bar {
  display: flex;
  gap: 8px;
}
</style>