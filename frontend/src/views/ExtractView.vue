<template>
  <div class="extract-view">
    <h3>结构化输出</h3>

    <div class="extract-card">
      <el-input
        v-model="inputText"
        type="textarea"
        :rows="6"
        placeholder="例如：我要买 10 台显示器，下周一送到上海"
      ></el-input>

      <div class="input-actions">
        <el-button @click="extract">提取信息</el-button>
        <el-button @click="clearText">清空</el-button>
      </div>

      <div v-if="result" class="result-box">
        <h4>提取结果：</h4>
        <pre>{{ result }}</pre>
      </div>

      <div v-if="error" class="error-box">
        <h4>错误：</h4>
        <p>{{ error }}</p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { extractJson } from '@/api/api'

const inputText = ref('')
const result = ref('')
const error = ref('')

const extract = async () => {
  if (!inputText.value.trim()) return

  result.value = ''
  error.value = ''

  try {
    const data = await extractJson(inputText.value)
    if (data.error) {
      error.value = data.error
    } else {
      result.value = data
    }
  } catch (e) {
    error.value = '请求失败：' + e.message
  }
}

const clearText = () => {
  inputText.value = ''
  result.value = ''
  error.value = ''
}
</script>

<style scoped>
.extract-view {
  max-width: 800px;
  margin: 20px auto;
  padding: 20px;
}
.extract-card {
  padding: 20px;
  border: 1px solid #dcdfe6;
  border-radius: 8px;
  background: #fafafa;
}
.input-actions {
  margin-top: 12px;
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