<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import {
  Layout, LayoutSider, LayoutContent, Menu, MenuItem, Button, Avatar, message,
} from 'ant-design-vue'
import {
  CheckSquareOutlined, SettingOutlined, LogoutOutlined, UserOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined,
} from '@ant-design/icons-vue'
import { useAuthStore } from './stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const collapsed = ref(false)

const selectedKeys = computed(() => {
  const path = route.path
  if (path.startsWith('/todos')) return ['/todos']
  if (path.startsWith('/settings')) return ['/settings']
  return [path]
})

function onMenuClick({ key }: { key: string | number }) {
  router.push(String(key))
}

const isLoginPage = computed(() => route.path === '/login')

async function handleLogout() {
  await auth.logout()
  message.success('已退出登录')
  router.push('/login')
}
</script>

<template>
  <div style="height: 100vh; overflow: hidden;">
    <!-- 登录页：无侧边栏 -->
    <router-view v-if="isLoginPage" style="height: 100%; overflow: auto;" />

    <!-- 其他页：侧边栏布局 -->
    <Layout v-else style="height: 100%; position: relative;">
      <LayoutSider
        v-model:collapsed="collapsed"
        collapsible
        :trigger="null"
        :width="200"
        theme="light"
        style="border-right: 1px solid var(--border); position: fixed; left: 0; top: 0; bottom: 0; z-index: 10"
      >
        <div style="display: flex; flex-direction: column; height: 100%">
          <div style="padding: 16px; text-align: center; border-bottom: 1px solid var(--border)">
            <h2 v-if="!collapsed" style="margin: 0; color: var(--primary); font-size: 16px">
              Scaffold · 管理
            </h2>
            <span v-else style="color: var(--primary); font-weight: bold; font-size: 18px">SC</span>
          </div>
          <Menu
            mode="inline"
            :selected-keys="selectedKeys"
            @click="onMenuClick"
            style="border-right: none; flex: 1; overflow-y: auto"
          >
            <MenuItem key="/todos">
              <CheckSquareOutlined />
              <span>示例数据</span>
            </MenuItem>
            <MenuItem key="/settings">
              <SettingOutlined />
              <span>系统设置</span>
            </MenuItem>
          </Menu>
          <div style="text-align: center; border-top: 1px solid var(--border); flex-shrink: 0">
            <Button
              type="text" size="small"
              :style="{ color: 'var(--text-tertiary)', width: '100%', height: '36px' }"
              @click="collapsed = !collapsed"
            >
              <MenuFoldOutlined v-if="!collapsed" />
              <MenuUnfoldOutlined v-else />
            </Button>
          </div>
          <div v-if="auth.user" style="padding: 12px; border-top: 1px solid var(--border); display: flex; align-items: center; gap: 8px; flex-shrink: 0">
            <Avatar :size="32" style="background: var(--primary); flex-shrink: 0">
              <template #icon><UserOutlined /></template>
            </Avatar>
            <div v-if="!collapsed" style="flex: 1; min-width: 0">
              <div style="font-size: 13px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">
                {{ auth.user.nickname }}
              </div>
              <div style="font-size: 11px; color: var(--text-tertiary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap">
                {{ auth.user.email }}
              </div>
            </div>
            <Button v-if="!collapsed" type="text" size="small" :style="{ color: 'var(--text-tertiary)' }" @click="handleLogout">
              <LogoutOutlined />
            </Button>
          </div>
        </div>
      </LayoutSider>
      <LayoutContent style="background: var(--bg); height: 100%; margin-left: 200px; overflow-y: auto;">
        <router-view />
      </LayoutContent>
    </Layout>
  </div>
</template>
