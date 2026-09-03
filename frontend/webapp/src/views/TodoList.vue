<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import {
  Card, Input, Button, Checkbox, Empty, Spin, message, Avatar,
} from 'ant-design-vue'
import { UserOutlined, DeleteOutlined, LogoutOutlined } from '@ant-design/icons-vue'
import { useAuthStore } from '../stores/auth'
import { listTodos, createTodo, updateTodo, deleteTodo, type Todo } from '../api/todo'
import { formatDateTime } from '../utils/datetime'

const router = useRouter()
const auth = useAuthStore()

const todos = ref<Todo[]>([])
const newTitle = ref('')
const loading = ref(false)

async function refresh() {
  loading.value = true
  try {
    // 列表接口在后端套了 cached_api（key 含 user_id），响应头 X-Cache: HIT/MISS 可观察。
    todos.value = await listTodos()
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

async function onToggle(todo: Todo) {
  try {
    await updateTodo(todo.id, { done: !todo.done })
    await refresh()
  } catch (e: any) {
    message.error(e.response?.data?.message || '更新失败')
  }
}

async function onDelete(todo: Todo) {
  try {
    await deleteTodo(todo.id)
    await refresh()
  } catch (e: any) {
    message.error(e.response?.data?.message || '删除失败')
  }
}

async function onLogout() {
  await auth.logout()
  router.push('/login')
}

onMounted(refresh)
</script>

<template>
  <div class="page">
    <header class="topbar">
      <div class="brand">Scaffold · 待办示例</div>
      <div class="actions">
        <span class="user-name" @click="router.push('/mine')">{{ auth.user?.nickname }}</span>
        <Button shape="circle" @click="router.push('/mine')">
          <template #icon><Avatar :size="24" style="background: var(--primary)"><UserOutlined /></Avatar></template>
        </Button>
        <Button type="text" @click="onLogout"><LogoutOutlined /></Button>
      </div>
    </header>

    <main class="content">
      <Card class="card">
        <div class="add-row">
          <Input
            v-model:value="newTitle"
            placeholder="新建一条待办…"
            @keyup.enter="onAdd"
          />
          <Button type="primary" @click="onAdd">添加</Button>
        </div>

        <Spin :spinning="loading">
          <Empty v-if="!todos.length" description="还没有待办" />
          <ul v-else class="todo-list">
            <li v-for="t in todos" :key="t.id" class="todo-item">
              <Checkbox :checked="t.done" @change="onToggle(t)" />
              <div class="todo-main">
                <span class="title" :class="{ done: t.done }">{{ t.title }}</span>
                <span class="created-at">{{ formatDateTime(t.created_at) }}</span>
              </div>
              <Button type="text" danger size="small" @click="onDelete(t)">
                <DeleteOutlined />
              </Button>
            </li>
          </ul>
        </Spin>
      </Card>
    </main>
  </div>
</template>

<style scoped>
.page { min-height: 100vh; background: var(--bg); }
.topbar {
  height: 56px; padding: 0 20px;
  display: flex; align-items: center; justify-content: space-between;
  background: var(--bg-white); border-bottom: 1px solid var(--border);
}
.brand { color: var(--primary); font-weight: 600; }
.actions { display: flex; align-items: center; gap: 8px; }
.user-name { color: var(--text-secondary); cursor: pointer; font-size: 13px; }
.content { max-width: 680px; margin: 24px auto; padding: 0 16px; }
.card { border-radius: 12px; }
.add-row { display: flex; gap: 8px; margin-bottom: 16px; }
.todo-list { list-style: none; padding: 0; margin: 0; }
.todo-item {
  display: flex; align-items: center; gap: 12px;
  padding: 10px 4px; border-bottom: 1px solid var(--border);
}
.todo-item .title { min-width: 0; color: var(--text-primary); }
.todo-item .title.done { color: var(--text-tertiary); text-decoration: line-through; }
.todo-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.todo-item .created-at { font-size: 12px; color: var(--text-tertiary); }
</style>
