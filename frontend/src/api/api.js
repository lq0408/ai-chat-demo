const API_BASE = ''

const request = async (url, options = {}) => {
  const res = await fetch(`${API_BASE}${url}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`)
  }
  return res.json()
}

/**
 * 普通对话（流式）
 * @param {string} message - 用户消息
 * @param {Array} history - 历史消息 [{role, content}, ...]
 */
export const chatStream = (question, history) => {
  return fetch(`${API_BASE}/api/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, history }),
  })
}

/**
 * 结构化输出（订单提取）
 * @param {string} inputText - 用户输入文本
 */
export const extractJson = (inputText) => {
  return request('/api/extract', {
    method: 'POST',
    body: JSON.stringify({ input_text: inputText }),
  })
}

/**
 * 业务助手（Tool Calling）
 * @param {string} message - 用户消息
 * @param {Array} history - 历史消息
 */
export const businessHandler = (message, history) => {
  return fetch(`${API_BASE}/api/business`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history }),
  })
}

/**
 * 知识库问答（RAG）
 * @param {string} question - 用户问题
 * @param {Array} history - 历史消息
 */
export const chatRag = (question, history) => {
  return fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, history }),
  })
}

/**
 * 上传文档
 * @param {File} file - 上传的文件
 */
export const uploadDocument = (file) => {
  const formData = new FormData()
  formData.append('file', file)
  return fetch(`${API_BASE}/api/documents/upload`, {
    method: 'POST',
    body: formData,
  })
}

/**
 * 获取已导入文档列表
 */
export const listDocuments = () => {
  return request('/api/documents/list')
}

/**
 * 删除文档
 * @param {string} docId - 文档 ID
 */
export const deleteDocument = (docId) => {
  return fetch(`${API_BASE}/api/documents/delete/${encodeURIComponent(docId)}`, {
    method: 'POST',
  })
}

/**
 * 上传数据分析文件（CSV / Excel）
 * @param {File} file - 上传的数据文件
 */
export const uploadAnalysisDataset = async (file) => {
  const formData = new FormData()
  formData.append('file', file)
  const res = await fetch(`${API_BASE}/api/analysis/upload`, {
    method: 'POST',
    body: formData,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`)
  }
  return data
}

/**
 * 向已上传的数据集发起自然语言分析
 * @param {string} datasetId - 上传接口返回的 dataset_id
 * @param {string} question - 分析问题
 */
export const askAnalysis = async (datasetId, question) => {
  const res = await fetch(`${API_BASE}/api/analysis/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dataset_id: datasetId, question }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`)
  }
  return data
}

/**
 * 启动多 Agent 状态机
 */
export const runAgent = async (message, threadId = null, datasetId = null) => {
  const res = await fetch(`${API_BASE}/api/agent/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      thread_id: threadId,
      dataset_id: datasetId,
    }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`)
  }
  return data
}

/**
 * 提交 HITL 人工审批决策，恢复执行
 */
export const resumeAgent = async (threadId, approved, comment = '') => {
  const res = await fetch(`${API_BASE}/api/agent/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      thread_id: threadId,
      approved,
      comment,
    }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`)
  }
  return data
}

/**
 * 流式启动多 Agent 状态机（SSE），每收到一条结构化事件回调 onEvent(event)
 */
export const runAgentStream = async (message, onEvent, threadId = null, datasetId = null) => {
  const res = await fetch(`${API_BASE}/api/agent/run/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      thread_id: threadId,
      dataset_id: datasetId,
    }),
  })
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => ({}))
    throw new Error(data.detail || `HTTP ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const rawLine of lines) {
      const line = rawLine.trim()
      if (!line.startsWith('data:')) continue
      const payload = line.slice(5).trim()
      if (!payload || payload === '[DONE]') continue
      try {
        onEvent(JSON.parse(payload))
      } catch {
        // 忽略偶发非 JSON 帧
      }
    }
  }
}