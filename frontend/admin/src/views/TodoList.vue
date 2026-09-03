<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  Card, Table, Button, Input, Space, Popconfirm, Tag, message,
} from 'ant-design-vue'
import { PlusOutlined } from '@ant-design/icons-vue'
import { listTodos, createTodo, updateTodo, deleteTodo, type Todo } from '../api/todo'
import { formatDateTime } from '../utils/datetime'

const data = ref<Todo[]>([])
const loading = ref(false)
const newTitle = ref('')

const columns = [
  { title: '标题', dataIndex: 'title', key: 'title' },
  { title: '状态', dataIndex: 'done', key: 'done', width: 120 },
  { title: '创建时间', dataIndex: 'created_at', key: 'created_at', width: 220 },
  { title: '操作', key: 'action', width: 180 },
]

async function refresh() {
  loading.value = true
  try {
    data.value = await listTodos()
  } catch (e: any) {
    // 401 由 axios 拦截器统一提示并跳登录页，页面不重复 toast
    if (e.response?.status !== 401) message.error(e.response?.data?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function onAdd() {
  const title = newTitle.value.trim()
  if (!title) return
  try {
    await createTodo(title)
    newTitle.value = ''
    await refresh()
  } catch (e: any) {
    message.error(e.response?.data?.message || '创建失败')
  }
}

async function onToggle(record: Todo) {
  try {
    await updateTodo(record.id, { done: !record.done })
    await refresh()
  } catch (e: any) {
    message.error(e.response?.data?.message || '更新失败')
  }
}

async function onDelete(id: string) {
  try {
    await deleteTodo(id)
    message.success('已删除')
    await refresh()
  } catch (e: any) {
    message.error(e.response?.data?.message || '删除失败')
  }
}

onMounted(refresh)
</script>

<template>
  <div class="list-page" style="padding: 16px;">
    <Card title="示例数据 · Todo">
      <div style="margin-bottom: 12px;">
        <Space>
          <Input v-model:value="newTitle" placeholder="新建一条待办…" style="width: 280px" @keyup.enter="onAdd" />
          <Button type="primary" @click="onAdd"><PlusOutlined />添加</Button>
        </Space>
      </div>
      <Table
        :columns="columns"
        :data-source="data"
        :loading="loading"
        row-key="id"
        :pagination="{ pageSize: 20, showSizeChanger: false }"
        :scroll="{ y: 'calc(100vh - 300px)' }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'done'">
            <Tag :color="record.done ? 'green' : 'default'">{{ record.done ? '已完成' : '待处理' }}</Tag>
          </template>
          <template v-else-if="column.key === 'created_at'">
            {{ formatDateTime((record as Todo).created_at) }}
          </template>
          <template v-else-if="column.key === 'action'">
            <Button type="link" size="small" @click="onToggle(record as Todo)">
              {{ record.done ? '标为待处理' : '标为完成' }}
            </Button>
            <Popconfirm title="确认删除？" @confirm="onDelete((record as Todo).id)">
              <Button type="link" size="small" danger>删除</Button>
            </Popconfirm>
          </template>
        </template>
      </Table>
    </Card>
  </div>
</template>
