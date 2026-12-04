<template>
  <el-container class="analysis-view">
    <el-header class="av-header">
      <div class="av-title">AI 数据分析助手</div>
      <div class="av-subtitle">上传 CSV / Excel → 自然语言提问 → 自动生成 pandas 代码计算 → 输出业务报告</div>
    </el-header>

    <el-main class="av-main">
      <!-- 1. 数据上传与画像区 -->
      <el-card class="section-card">
        <template #header>
          <div class="card-header">
            <span>① 上传数据表</span>
            <div v-if="dataset" class="dataset-meta">
              <el-tag type="success">{{ dataset.filename }}</el-tag>
              <el-tag type="info">{{ dataset.rows }} 行 × {{ dataset.columns.length }} 列</el-tag>
            </div>
          </div>
        </template>

        <div class="upload-bar">
          <el-button
            type="primary"
            :loading="uploading"
            :disabled="uploading"
            @click="pickFile"
          >
            {{ dataset ? '重新上传文件' : '选择 CSV / Excel 文件' }}
          </el-button>
          <input
            ref="fileInput"
            type="file"
            accept=".csv,.tsv,.txt,.xlsx,.xls"
            style="display: none"
            @change="onFileSelected"
          />
          <span class="upload-hint">支持 .csv / .tsv / .xlsx / .xls（自动识别 UTF-8 / GBK 编码）</span>
        </div>

        <!-- 数据画像折叠面板 -->
        <el-collapse v-if="dataset" v-model="profileExpanded" class="profile-collapse">
          <el-collapse-item title="查看数据画像（列类型、缺失率、前 5 行样例）" name="profile">
            <div class="columns-tags">
              <el-tag
                v-for="col in dataset.columns"
                :key="col"
                size="small"
                effect="plain"
              >
                {{ col }}
              </el-tag>
            </div>
            <pre class="code-block">{{ dataset.profile }}</pre>
          </el-collapse-item>
        </el-collapse>
      </el-card>

      <!-- 2. 自然语言提问区 -->
      <el-card class="section-card">
        <template #header>
          <div class="card-header">
            <span>② 提出分析问题</span>
            <el-button
              v-if="records.length > 0"
              size="small"
              text
              type="danger"
              @click="records = []"
            >
              清空记录
            </el-button>
          </div>
        </template>

        <div class="ask-row">
          <el-input
            v-model="question"
            placeholder="例如：各地区的总销售额是多少？按从高到低排序"
            :disabled="!dataset || analyzing"
            clearable
            @keyup.enter="handleAsk"
          />
          <el-button
            type="primary"
            :loading="analyzing"
            :disabled="!dataset || analyzing || !question.trim()"
            @click="handleAsk"
          >
            开始分析
          </el-button>
        </div>

        <!-- 快捷示例问题：演示时一键点击，不用手打 -->
        <div class="sample-questions">
          <span class="sample-label">示例问题：</span>
          <el-button
            v-for="q in sampleQuestions"
            :key="q"
            size="small"
            plain
            :disabled="!dataset || analyzing"
            @click="useSampleQuestion(q)"
          >
            {{ q }}
          </el-button>
        </div>
      </el-card>

      <!-- 3. 分析结果列表（最新在最上面） -->
      <div v-if="records.length === 0" class="empty-wrap">
        <el-empty
          :description="dataset ? '数据已就绪，输入问题或点击上方示例开始分析' : '请先上传一份 CSV 或 Excel 数据表'"
        />
      </div>

      <el-card
        v-for="(item, idx) in records"
        :key="item.id"
        class="section-card result-card"
      >
        <template #header>
          <div class="card-header">
            <span class="record-question">Q{{ records.length - idx }}：{{ item.question }}</span>
            <div class="record-badges">
              <el-tag :type="item.success ? 'success' : 'danger'" size="small">
                {{ item.success ? '分析成功' : '执行失败' }}
              </el-tag>
              <el-tag type="info" size="small">尝试 {{ item.attempts }} 次</el-tag>
            </div>
          </div>
        </template>

        <!-- 失败提示 -->
        <el-alert
          v-if="!item.success"
          :title="'代码执行失败：' + item.error"
          type="error"
          show-icon
          :closable="false"
          class="mb-12"
        />

        <!-- 成功：AI 分析报告 -->
        <div v-if="item.success && item.report" class="block-section">
          <div class="block-title">AI 分析报告</div>
          <div class="report-box">{{ item.report }}</div>
        </div>

        <!-- 成功：真实计算结果（自动适配 table / series / 标量） -->
        <div v-if="item.success && item.result !== null" class="block-section">
          <div class="block-title">真实计算结果</div>

          <!-- 情况 A：DataFrame 表格 -->
          <template v-if="item.result?.type === 'table'">
            <el-table
              :data="item.result.rows"
              border
              stripe
              size="small"
              max-height="320"
              style="width: 100%"
            >
              <el-table-column
                v-for="col in item.result.columns"
                :key="col"
                :prop="col"
                :label="col"
                min-width="110"
              />
            </el-table>
            <div class="result-footnote">共 {{ item.result.total_rows }} 行（最多展示前 50 行）</div>
          </template>

          <!-- 情况 B：Series 序列 -->
          <template v-else-if="item.result?.type === 'series'">
            <el-table
              :data="item.result.data"
              border
              stripe
              size="small"
              max-height="320"
              style="width: 100%"
            >
              <el-table-column prop="label" label="分组 / 项" min-width="140" />
              <el-table-column prop="value" :label="item.result.name || '数值'" min-width="120" />
            </el-table>
            <div class="result-footnote">共 {{ item.result.total_items }} 项（最多展示前 50 项）</div>
          </template>

          <!-- 情况 C：单个数值、字符串、字典或列表 -->
          <template v-else>
            <pre class="code-block">{{ formatPlainResult(item.result) }}</pre>
          </template>
        </div>

        <!-- 可折叠查看模型生成的 pandas 代码（面试展示“真计算非编造”的加分项） -->
        <el-collapse v-if="item.code" class="code-collapse">
          <el-collapse-item title="查看 AI 生成并执行的 pandas 代码" name="code">
            <pre class="code-block">{{ item.code }}</pre>
          </el-collapse-item>
        </el-collapse>
      </el-card>
    </el-main>
  </el-container>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { uploadAnalysisDataset, askAnalysis } from '@/api/api'

const fileInput = ref(null)
const uploading = ref(false)
const analyzing = ref(false)

// 当前已上传的数据集元信息：{ dataset_id, filename, rows, columns, profile }
const dataset = ref(null)
const profileExpanded = ref(['profile'])

const question = ref('')
const records = ref([])

const sampleQuestions = [
  '各地区的总销售额是多少？按从高到低排序',
  '哪种商品的销售额占比最高？占总销售额的百分比是多少？',
  '统计每个月的订单数量和总销售额趋势',
]

const pickFile = () => {
  fileInput.value?.click()
}

const onFileSelected = async (e) => {
  const file = e.target.files?.[0]
  if (!file || uploading.value) return

  uploading.value = true
  try {
    const res = await uploadAnalysisDataset(file)
    dataset.value = res
    // 上传新数据集后清空旧分析记录，避免混淆数据来源
    records.value = []
    profileExpanded.value = ['profile']
    ElMessage.success(`上传成功：${res.filename}（${res.rows} 行）`)
  } catch (err) {
    ElMessage.error('上传失败：' + err.message)
  } finally {
    uploading.value = false
    // 清空 input 值，确保用户修改同名文件后重新选择也能触发 change
    e.target.value = ''
  }
}

const useSampleQuestion = (q) => {
  question.value = q
  handleAsk()
}

const handleAsk = async () => {
  const q = question.value.trim()
  if (!dataset.value || !q || analyzing.value) return

  analyzing.value = true
  try {
    const res = await askAnalysis(dataset.value.dataset_id, q)
    records.value.unshift({
      id: Date.now(),
      ...res,
    })
    question.value = ''
    // 提问后自动折叠数据画像，把屏幕空间留给报告和表格
    profileExpanded.value = []
  } catch (err) {
    ElMessage.error('分析请求失败：' + err.message)
  } finally {
    analyzing.value = false
  }
}

const formatPlainResult = (val) => {
  if (typeof val === 'object' && val !== null) {
    return JSON.stringify(val, null, 2)
  }
  return String(val)
}
</script>

<style scoped>
.analysis-view {
  height: 100%;
}
.av-header {
  height: auto;
  padding: 12px 20px;
  border-bottom: 1px solid #dcdfe6;
}
.av-title {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}
.av-subtitle {
  margin-top: 4px;
  font-size: 12px;
  color: #909399;
}
.av-main {
  padding: 20px;
}
.section-card {
  margin-bottom: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-weight: 600;
}
.dataset-meta,
.record-badges {
  display: flex;
  gap: 8px;
}
.upload-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.upload-hint {
  font-size: 12px;
  color: #909399;
}
.profile-collapse {
  margin-top: 14px;
}
.columns-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.ask-row {
  display: flex;
  gap: 10px;
}
.sample-questions {
  margin-top: 12px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.sample-label {
  font-size: 12px;
  color: #606266;
}
.empty-wrap {
  padding: 24px 0;
}
.record-question {
  color: #303133;
}
.block-section {
  margin-bottom: 14px;
}
.block-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 8px;
}
.report-box {
  background: #f8fafc;
  border: 1px solid #e4e7ed;
  border-radius: 6px;
  padding: 14px 16px;
  line-height: 1.75;
  white-space: pre-wrap;
  word-break: break-word;
  color: #303133;
  font-size: 14px;
}
.code-block {
  margin: 0;
  background: #1e1e1e;
  color: #d4d4d4;
  padding: 12px 14px;
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre;
}
.result-footnote {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
  text-align: right;
}
.code-collapse {
  margin-top: 8px;
}
.mb-12 {
  margin-bottom: 12px;
}
</style>