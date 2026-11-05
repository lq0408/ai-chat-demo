<template>
  <div class="knowledge-view">
    <h3>知识库管理</h3>

    <div class="upload-area">
      <el-upload
        class="upload-demo"
        ref="uploadRef"
        action="/api/documents/upload"
        :on-success="handleUploadSuccess"
        :on-error="handleUploadError"
        :before-upload="beforeUpload"
        :limit="1"
        accept=".txt,.md,.markdown,.csv"
      >
        <el-button>点击上传文档</el-button>
      </el-upload>
    </div>

    <div class="doc-list">
      <h4>已导入文档：</h4>
      <el-table :data="documents" style="width: 100%">
        <el-table-column prop="doc_id" label="文档名称" width="200"></el-table-column>
        <el-table-column prop="chunks" label="片段数" width="100"></el-table-column>
        <el-table-column label="操作" width="150">
          <template #default="scope">
            <el-button size="small" @click="deleteDoc(scope.row.doc_id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import {
  uploadDocument as uploadDocumentApi,
  listDocuments as listDocumentsApi,
  deleteDocument as deleteDocumentApi,
} from '@/api/api'

const documents = ref([])
const uploadRef = ref(null)

const beforeUpload = (file) => {
  const isTxt =
    file.name.endsWith('.txt') ||
    file.name.endsWith('.md') ||
    file.name.endsWith('.markdown') ||
    file.name.endsWith('.csv')
  if (!isTxt) {
    alert('只能上传 .txt/.md/.markdown/.csv 文件')
    return false
  }
  return true
}

const handleUploadSuccess = (response, file) => {
  loadDocuments()
  uploadRef.value.clearFiles()
}

const handleUploadError = (err, file) => {
  alert('上传失败，请检查后端服务是否运行')
  uploadRef.value.clearFiles()
}

const loadDocuments = async () => {
  try {
    const res = await listDocumentsApi()
    documents.value = res
  } catch (e) {
    alert('获取文档列表失败，请确认后端服务已启动')
  }
}

const deleteDoc = async (docId) => {
  if (!confirm(`确定删除文档 ${docId}？`)) return
  try {
    await deleteDocumentApi(docId)
    alert('删除成功')
    loadDocuments()
  } catch (e) {
    alert('删除失败')
  }
}

onMounted(() => {
  loadDocuments()
})
</script>

<style scoped>
.knowledge-view {
  max-width: 800px;
  margin: 20px auto;
  padding: 20px;
}
.upload-area {
  margin-bottom: 20px;
}
</style>