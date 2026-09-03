<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Card, Form, FormItem, Input, InputPassword, Button, Tabs, TabPane, message } from 'ant-design-vue'
import { useAuthStore } from '../stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const activeTab = ref<'login' | 'register'>('login')

const loginForm = reactive({ email: '', password: '' })
const registerForm = reactive({ email: '', password: '', nickname: '' })
const loading = ref(false)

async function onLogin() {
  if (!loginForm.email || !loginForm.password) {
    message.warning('请输入邮箱和密码')
    return
  }
  loading.value = true
  try {
    await auth.login(loginForm.email, loginForm.password)
    message.success('登录成功')
    // 守卫跳来时带 redirect，登录后回原目标页
    router.push((route.query.redirect as string) || '/')
  } catch (e: any) {
    message.error(e.response?.data?.message || '登录失败')
  } finally {
    loading.value = false
  }
}

async function onRegister() {
  if (!registerForm.email || !registerForm.password || !registerForm.nickname) {
    message.warning('请完整填写')
    return
  }
  if (registerForm.password.length < 8) {
    message.warning('密码至少 8 位')
    return
  }
  loading.value = true
  try {
    const { register } = await import('../api/auth')
    await register(registerForm.email, registerForm.password, registerForm.nickname)
    message.success('注册成功，请登录')
    loginForm.email = registerForm.email
    loginForm.password = registerForm.password
    activeTab.value = 'login'
    await onLogin()
  } catch (e: any) {
    message.error(e.response?.data?.message || '注册失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <Card class="login-card" :bordered="false">
      <h2 class="title">Scaffold · Webapp</h2>
      <p class="subtitle">企业级微服务脚手架示例（C 端）</p>

      <Tabs v-model:activeKey="activeTab" centered>
        <TabPane key="login" tab="登录">
          <Form layout="vertical" @keyup.enter="onLogin">
            <FormItem label="邮箱">
              <Input v-model:value="loginForm.email" placeholder="email@example.com" />
            </FormItem>
            <FormItem label="密码">
              <InputPassword v-model:value="loginForm.password" placeholder="密码" />
            </FormItem>
            <Button type="primary" block :loading="loading" @click="onLogin">登录</Button>
          </Form>
        </TabPane>
        <TabPane key="register" tab="注册">
          <Form layout="vertical">
            <FormItem label="昵称">
              <Input v-model:value="registerForm.nickname" placeholder="昵称" />
            </FormItem>
            <FormItem label="邮箱">
              <Input v-model:value="registerForm.email" placeholder="email@example.com" />
            </FormItem>
            <FormItem label="密码">
              <InputPassword v-model:value="registerForm.password" placeholder="至少 8 位" />
            </FormItem>
            <Button type="primary" block :loading="loading" @click="onRegister">注册并登录</Button>
          </Form>
        </TabPane>
      </Tabs>
    </Card>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg);
}
.login-card {
  width: 380px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.06);
}
.title {
  text-align: center;
  color: var(--primary);
  margin: 0 0 4px;
}
.subtitle {
  text-align: center;
  color: var(--text-tertiary);
  margin: 0 0 16px;
  font-size: 13px;
}
</style>
