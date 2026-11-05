<template>
  <div class="business-view">
    <h3>业务助手</h3>

    <div class="input-area">
      <el-input
        v-model="message"
        type="textarea"
        :rows="6"
        placeholder="例如：查询订单 1，或查询显示器库存，或创建订单"
      ></el-input>
      <el-button @click="sendMessage" :disabled="sending">
        {{ sending ? '处理中...' : '提交' }}
      </el-button>
    </div>

    <div v-if="result" class="result-box">
      <h4>处理结果：</h4>
      <div class="result-content">{{ result }}</div>
    </div>

    <div v-if="error" class="error-box">
      <h4>错误：</h4>
      <p>{{ error }}</p>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { businessHandler } from '@/api/api'

const message = ref('')
const result = ref('')
const sending = ref(false)
const error = ref('')

const sendMessage = async () => {
  if (!message.value.trim()) return

  sending.value = true
  error.value = ''
  result.value = ''

  try {
    const res = await businessHandler(message.value, [])
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    result.value = data.response || ''
  } catch (e) {
    error.value = '请求失败：' + e.message
  } finally {
    sending.value = false
  }
}
</script>

<style scoped>
.business-view {
  max-width: 800px;
  margin: 20px auto;
  padding: 20px;
}
.input-area {
  margin-bottom: 16px;
}
.result-box {
  margin-top: 16px;
  padding: 12px;
  background: #f0f9ff;
  border: 1px solid #b3d8ff;
  border-radius: 6px;
}
.result-box h4 {
  margin-top: 0;
  margin-bottom: 8px;
  color: #1f55ad;
}
.result-content {
  white-space: pre-wrap;
}
.error-box {
  margin-top: 16px;
  padding: 12px;
  background: #fef1f1;
  border: 1px solid #f7c7c7;
  border-radius: 6px;
}
.error-box h4 {
  margin-top: 0;
  margin-bottom: 8px;
  color: #d32f2f;
}
</style>