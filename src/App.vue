<template>
  <main class="shell">
    <section class="topbar">
      <div>
        <h1>沐曦岗位推荐</h1>
        <p>先用招聘字段缩小范围，再让 AI 从语义相关的岗位里帮你挑重点。</p>
      </div>
      <button class="ghost-button" @click="loadJobs">
        <RefreshCw :size="16" />
        刷新
      </button>
    </section>

    <section class="workspace">
      <aside class="filters">
        <div class="panel-title">
          <SlidersHorizontal :size="18" />
          筛选条件
        </div>

        <label>
          招聘类型
          <div class="segments">
            <button
              v-for="item in channels"
              :key="item.key"
              :class="{ active: channel === item.key }"
              @click="setChannel(item.key)"
            >
              {{ item.name }}
              <span>{{ item.total }}</span>
            </button>
          </div>
        </label>

        <label>
          关键词
          <div class="input-wrap">
            <Search :size="16" />
            <input v-model.trim="keyword" placeholder="岗位名称、部门或 JD 关键词" @keydown.enter="applyFilters" />
          </div>
        </label>

        <label v-for="field in visibleFilterFields" :key="field.key">
          {{ field.label }}
          <select v-model="filters[field.key]">
            <option value="">不限</option>
            <option v-for="option in filterOptions[field.key] || []" :key="option" :value="option">
              {{ option }}
            </option>
          </select>
        </label>

        <div class="filter-actions">
          <button class="primary-button" @click="applyFilters">
            <Search :size="16" />
            查询岗位
          </button>
          <button class="ghost-button" @click="resetFilters">
            <X :size="16" />
            清空
          </button>
        </div>
      </aside>

      <section class="results">
        <div class="result-head">
          <div>
            <strong>{{ currentChannelName }}</strong>
            <span>{{ total }} 个岗位</span>
          </div>
          <span v-if="loading">加载中...</span>
        </div>

        <div v-if="errorMessage" class="inline-error">{{ errorMessage }}</div>

        <div v-if="jobs.length" class="job-list">
          <article
            v-for="job in jobs"
            :key="job.id"
            class="job-card"
            tabindex="0"
            role="button"
            @click="openJobDetail(job)"
            @keydown.enter="openJobDetail(job)"
          >
            <header>
              <div>
                <h2>{{ job.job_name }}</h2>
                <p>{{ job.department || '部门未注明' }} / {{ job.job_function || '职能未注明' }}</p>
              </div>
              <span>{{ channelLabel(job.channel) }}</span>
            </header>
            <div class="meta">
              <span><MapPin :size="14" />{{ job.city || '地点未注明' }}</span>
              <span v-if="job.education"><GraduationCap :size="14" />{{ job.education }}</span>
              <span v-if="job.experience"><BriefcaseBusiness :size="14" />{{ job.experience }}</span>
              <span v-if="job.commitment"><Building2 :size="14" />{{ job.commitment }}</span>
            </div>
            <p class="detail">{{ job.job_detail_preview || '暂无岗位详情摘要' }}</p>
            <div class="card-actions">
              <button class="detail-button" @click.stop="openJobDetail(job)">查看详情</button>
            </div>
          </article>
        </div>

        <div v-else class="empty">
          {{ loading ? '正在读取岗位...' : '没有匹配岗位，换个条件试试。' }}
        </div>

        <div v-if="total > 0" class="pagination">
          <div>第 {{ page }} / {{ totalPages }} 页</div>
          <div class="page-actions">
            <button class="ghost-button" :disabled="page <= 1 || loading" @click="goPage(page - 1)">上一页</button>
            <button
              v-for="item in pageButtons"
              :key="item"
              :class="['page-button', { active: item === page }]"
              :disabled="loading"
              @click="goPage(item)"
            >
              {{ item }}
            </button>
            <button class="ghost-button" :disabled="page >= totalPages || loading" @click="goPage(page + 1)">
              下一页
            </button>
          </div>
        </div>
      </section>
    </section>

    <button class="chat-fab" @click="chatOpen = true" aria-label="AI 岗位推荐">
      <MessageCircle :size="24" />
    </button>

    <section v-if="chatOpen" class="chat-panel">
      <header>
        <div>
          <Sparkles :size="18" />
          <strong>AI 岗位推荐</strong>
        </div>
        <button @click="chatOpen = false" aria-label="关闭推荐面板">
          <X :size="18" />
        </button>
      </header>
      <textarea
        v-model.trim="message"
        placeholder="告诉我你的背景和偏好，例如：2027 届硕士，想做 GPU 验证，优先上海/杭州，希望偏底层一些。"
      />
      <button class="primary-button" :disabled="recommending" @click="recommend">
        <Send :size="16" />
        {{ recommending ? '推荐中...' : '生成推荐' }}
      </button>
      <div class="recommendation">
        <div v-if="recommendMeta" class="flow-meta">{{ recommendMeta }}</div>
        <div v-if="recommendStatus" class="stream-status">{{ recommendStatus }}</div>
        <pre v-if="recommendation">{{ recommendation }}</pre>
        <p v-else-if="!recommendStatus">会先按当前筛选条件从 MySQL 初筛，再用 Milvus 根据你的描述语义召回，最后交给 LLM 流式生成推荐理由。</p>
      </div>
      <div v-if="recommendedJobs.length" class="mini-jobs">
        <strong>本次送入 LLM 的候选岗位</strong>
        <article
          v-for="job in recommendedJobs"
          :key="job.id"
          class="mini-job"
          tabindex="0"
          role="button"
          @click="openJobDetail(job)"
          @keydown.enter.prevent="openJobDetail(job)"
          @keydown.space.prevent="openJobDetail(job)"
        >
          <div>
            <span class="mini-job-name">{{ job.job_name }}</span>
            <small>{{ job.city || '地点未注明' }} / {{ job.department || '部门未注明' }}</small>
          </div>
          <span class="mini-detail-link">查看详情</span>
        </article>
      </div>
    </section>

    <div v-if="detailJob" class="modal-backdrop" @click.self="closeJobDetail">
      <section class="job-modal" role="dialog" aria-modal="true" :aria-label="`${detailJob.job_name} 岗位详情`">
        <header>
          <div>
            <span class="modal-kicker">{{ channelLabel(detailJob.channel) }}</span>
            <h2>{{ detailJob.job_name }}</h2>
          </div>
          <button aria-label="关闭岗位详情" @click="closeJobDetail">
            <X :size="18" />
          </button>
        </header>

        <div class="modal-meta">
          <span v-for="item in detailTags" :key="item.label">{{ item.label }}：{{ item.value }}</span>
        </div>

        <div class="modal-section">
          <h3>岗位职责与任职要求</h3>
          <pre>{{ detailJob.job_detail || '暂无完整岗位详情' }}</pre>
        </div>
      </section>
    </div>
  </main>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

const API = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001'
const channels = ref([])
const channel = ref('social')
const filterOptions = ref({})
const filters = reactive({})
const keyword = ref('')
const jobs = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 8
const loading = ref(false)
const chatOpen = ref(false)
const message = ref('')
const recommendation = ref('')
const recommendedJobs = ref([])
const recommendMeta = ref('')
const recommendStatus = ref('')
const recommending = ref(false)
const detailJob = ref(null)
const errorMessage = ref('')

const fieldLabels = {
  city: '城市',
  department: '部门',
  job_function: '职能',
  education: '学历',
  commitment: '职位性质',
  experience: '经验'
}

const visibleFilterFields = computed(() =>
  Object.keys(filterOptions.value).map((key) => ({ key, label: fieldLabels[key] || key }))
)

const currentChannelName = computed(() => channelLabel(channel.value))
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const pageButtons = computed(() => {
  const pages = []
  const start = Math.max(1, page.value - 2)
  const end = Math.min(totalPages.value, start + 4)
  for (let i = Math.max(1, end - 4); i <= end; i += 1) {
    pages.push(i)
  }
  return pages
})
const detailTags = computed(() => {
  if (!detailJob.value) return []
  return [
    { label: '城市', value: detailJob.value.city },
    { label: '部门', value: detailJob.value.department },
    { label: '职能', value: detailJob.value.job_function },
    { label: '学历', value: detailJob.value.education },
    { label: '经验', value: detailJob.value.experience },
    { label: '职位性质', value: detailJob.value.commitment }
  ].filter((item) => item.value)
})

function channelLabel(key) {
  return channels.value.find((item) => item.key === key)?.name || key
}

async function fetchJson(url, options) {
  const response = await fetch(url, options)
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(error.detail || '请求失败')
  }
  return response.json()
}

async function loadChannels() {
  const data = await fetchJson(`${API}/api/channels`)
  channels.value = data.items
}

async function loadFilters() {
  const data = await fetchJson(`${API}/api/filters/${channel.value}`)
  filterOptions.value = data.filters
  Object.keys(filters).forEach((key) => delete filters[key])
  Object.keys(data.filters).forEach((key) => {
    filters[key] = ''
  })
}

async function loadJobs() {
  loading.value = true
  errorMessage.value = ''
  try {
    const offset = (page.value - 1) * pageSize
    const params = new URLSearchParams({ limit: String(pageSize), offset: String(offset) })
    if (keyword.value) params.set('keyword', keyword.value)
    for (const [key, value] of Object.entries(filters)) {
      if (value) params.set(key, value)
    }
    const data = await fetchJson(`${API}/api/jobs/${channel.value}?${params.toString()}`)
    jobs.value = data.items
    total.value = data.total
    if (page.value > totalPages.value) {
      page.value = totalPages.value
      await loadJobs()
    }
  } catch (error) {
    errorMessage.value = error.message
    jobs.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function setChannel(key) {
  channel.value = key
}

async function resetFilters() {
  keyword.value = ''
  page.value = 1
  Object.keys(filters).forEach((key) => {
    filters[key] = ''
  })
  clearRecommendation()
  await loadJobs()
}

async function applyFilters() {
  page.value = 1
  await loadJobs()
}

async function goPage(nextPage) {
  const normalized = Math.min(Math.max(1, nextPage), totalPages.value)
  if (normalized === page.value && jobs.value.length) return
  page.value = normalized
  await loadJobs()
}

async function recommend() {
  recommending.value = true
  recommendation.value = ''
  recommendedJobs.value = []
  recommendMeta.value = ''
  recommendStatus.value = '正在准备推荐...'
  try {
    const activeFilters = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
    const response = await fetch(`${API}/api/recommend/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        channel: channel.value,
        filters: activeFilters,
        keyword: keyword.value || null,
        message: message.value
      })
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(error.detail || '推荐请求失败')
    }
    if (!response.body) {
      throw new Error('浏览器不支持流式响应')
    }
    await readRecommendationStream(response.body)
  } catch (error) {
    recommendStatus.value = ''
    recommendation.value = recommendation.value
      ? `${recommendation.value}\n\n[错误] ${error.message}`
      : error.message
  } finally {
    recommending.value = false
  }
}

async function readRecommendationStream(body) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      handleStreamLine(line)
    }
    if (done) break
  }
  if (buffer.trim()) {
    handleStreamLine(buffer)
  }
}

function handleStreamLine(line) {
  if (!line.trim()) return
  const event = JSON.parse(line)
  if (event.type === 'status') {
    recommendStatus.value = event.message || ''
  } else if (event.type === 'meta') {
    recommendedJobs.value = event.jobs || []
    const meta = event.meta || {}
    recommendMeta.value =
      meta.retrieval_note || `初筛 ${meta.candidate_total || 0} 条，召回 ${meta.retrieved_total || 0} 条。`
  } else if (event.type === 'delta') {
    recommendStatus.value = ''
    recommendation.value += event.content || ''
  } else if (event.type === 'error') {
    throw new Error(event.message || '流式推荐失败')
  } else if (event.type === 'done') {
    recommendStatus.value = ''
  }
}

function openJobDetail(job) {
  detailJob.value = job
}

function closeJobDetail() {
  detailJob.value = null
}

function clearRecommendation() {
  recommendation.value = ''
  recommendedJobs.value = []
  recommendMeta.value = ''
  recommendStatus.value = ''
}

function handleKeydown(event) {
  if (event.key === 'Escape' && detailJob.value) {
    closeJobDetail()
  }
}

watch(channel, async () => {
  closeJobDetail()
  page.value = 1
  try {
    await loadFilters()
    await loadJobs()
  } catch (error) {
    errorMessage.value = error.message
  }
})

onMounted(async () => {
  window.addEventListener('keydown', handleKeydown)
  try {
    await loadChannels()
    await loadFilters()
    await loadJobs()
  } catch (error) {
    errorMessage.value = error.message
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
})
</script>
