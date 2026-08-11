<script setup lang="ts">
import { useRouter } from 'vue-router'
import { Card, Descriptions, DescriptionsItem, Button, message } from 'ant-design-vue'
import { useAuthStore } from '../stores/auth'

const router = useRouter()
const auth = useAuthStore()

async function onLogout() {
  await auth.logout()
  message.success('已退出登录')
  router.push('/login')
}
</script>

<template>
  <div class="page">
    <header class="topbar"><span class="back" @click="router.push('/')">← 返回</span></header>
    <main class="content">
      <Card title="我的信息" class="card">
        <Descriptions :column="1" bordered>
          <DescriptionsItem label="用户 ID">{{ auth.user?.id }}</DescriptionsItem>
          <DescriptionsItem label="昵称">{{ auth.user?.nickname }}</DescriptionsItem>
          <DescriptionsItem label="邮箱">{{ auth.user?.email }}</DescriptionsItem>
          <DescriptionsItem label="角色">{{ auth.user?.roles?.join(', ') }}</DescriptionsItem>
          <DescriptionsItem label="状态">{{ auth.user?.status }}</DescriptionsItem>
        </Descriptions>
        <div class="logout">
          <Button danger @click="onLogout">退出登录</Button>
        </div>
      </Card>
    </main>
  </div>
</template>

<style scoped>
.page { min-height: 100vh; background: var(--bg); }
.topbar { height: 56px; padding: 0 20px; display: flex; align-items: center; background: var(--bg-white); border-bottom: 1px solid var(--border); }
.back { color: var(--primary); cursor: pointer; }
.content { max-width: 680px; margin: 24px auto; padding: 0 16px; }
.card { border-radius: 12px; }
.logout { margin-top: 20px; }
</style>
