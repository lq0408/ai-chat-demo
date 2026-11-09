<template>
  <el-container class="knowledge-view">
    <el-header class="kv-header">
      <div class="kv-title">知识库管理</div>
    </el-header>

    <el-main class="kv-main">
      <el-row :gutter="24">
        <el-col :span="12">
          <el-card>
            <template #header>
              <div class="card-title">上传知识库文档</div>
            </template>
            <div class="upload-zone">
              <el-button
                @click="pickFile"
                type="primary"
                :loading="uploading"
                :disabled="uploading"
              >选择文件</el-button>
              <input
                ref="fileInput"
                type="file"
                accept=".txt,.md,.markdown,.csv"
                style="display: none"
                @change="onFileSelected"
              />
              <div class="upload-hint">
                支持 .txt / .md / .markdown / .csv
              </div>
            </div>
          </el-card>
        </el-col>

        <el-col :span="12">
          <el-card>
            <template #header>
              <div class="card-title">我的文档（共 {{ documents.length }} 个）</div>
            </template>
            <el-table :data="documents" style="width: 100%">
              <el-table-column prop="filename" label="文件名" />
              <el-table-column prop="chunk_count" label="向量片段数" />
              <el-table-column prop="created_at" label="上传时间" />
            </el-table>
          </el-card>
        </el-col>
      </el-row>
    </el-main>
  </el-container>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { uploadDocumentV1, listDocumentsV1 } from '@/api/api-v1'

const fileInput = ref(null)
const documents = ref([])
const uploading = ref(false)

const loadDocuments = async () => {
  try {
    documents.value = await listDocumentsV1()
  } catch (e) {
    ElMessage.error('加载文档列表失败：' + e.message)
  }
}

const pickFile = () => {
  fileInput.value.click()
}

const onFileSelected = async (e) => {
  const file = e.target.files[0]
  if (!file || uploading.value) return

  uploading.value = true

  try {
    // API 封装负责解析响应并统一处理 HTTP 错误。
    const result = await uploadDocumentV1(file)
    ElMessage.success(result.message || '上传成功')
    await loadDocuments()
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    uploading.value = false
    e.target.value = ''
  }
}

onMounted(() => {
  loadDocuments()
})
</script>

<style scoped>
.kv-header {
  height: 48px;
  line-height: 48px;
  padding: 0 20px;
  font-size: 18px;
  font-weight: 600;
  border-bottom: 1px solid #dcdfe6;
}
.kv-main {
  padding: 24px;
}
.upload-zone {
  margin-top: 24px;
  text-align: center;
}
.upload-hint {
  margin-top: 12px;
  font-size: 12px;
  color: #909399;
}
</style>