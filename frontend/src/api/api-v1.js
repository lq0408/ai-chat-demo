const API_V1 = ''

const request = async (url, options = {}) => {
  const { headers, ...fetchOptions } = options
  const res = await fetch(`${API_V1}${url}`, {
    ...fetchOptions,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(`HTTP ${res.status}: ${text}`)
  }
  return res.json()
}

// ---------- 会话 ----------
export const createSession = (title = '新对话') =>
  request('/api/v1/sessions', {
    method: 'POST',
    body: JSON.stringify({ title }),
  })

export const listSessions = () => request('/api/v1/sessions')

export const getSession = (sessionId) =>
  request(`/api/v1/sessions/${sessionId}`)

export const delSession = (sessionId) =>
  request(`/api/v1/sessions/delete/${sessionId}`,{
    method: 'POST'
  })

export const listMessages = (sessionId) =>
  request(`/api/v1/sessions/${sessionId}/messages`)

// 供需要单独保存消息的其他页面使用；PgChatView 的 RAG 流程由后端统一保存。
export const saveMessage = (sessionId, role, content) =>
  request('/api/v1/messages', {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, role, content }),
  })

// ---------- 文档 ----------
export const uploadDocumentV1 = async (file) => {
  const formData = new FormData()
  formData.append('file', file)
  const res = await fetch(`${API_V1}/api/v1/documents/upload`, {
    method: 'POST',
    body: formData,
  })
  const result = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(result.detail || `HTTP ${res.status}: 上传失败`)
  }
  return result
}

export const listDocumentsV1 = () => request('/api/v1/documents')

// ---------- RAG ----------
export const ragAsk = (question, sessionId, topK = 5) =>
  request('/api/v1/rag/ask', {
    method: 'POST',
    body: JSON.stringify({ question, session_id: sessionId, top_k: topK }),
  })
