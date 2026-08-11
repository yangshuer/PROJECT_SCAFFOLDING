<script setup lang="ts">
import { Card, Descriptions, DescriptionsItem, Tag } from 'ant-design-vue'
import { GATEWAY_URL } from '../utils/gateway'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
</script>

<template>
  <div style="padding: 16px;">
    <Card title="系统设置">
      <Descriptions :column="1" bordered>
        <DescriptionsItem label="网关地址（GATEWAY_URL）">
          <Tag v-if="GATEWAY_URL" color="blue">{{ GATEWAY_URL }}</Tag>
          <Tag v-else color="orange">空（dev 走 vite proxy → localhost:8080）</Tag>
        </DescriptionsItem>
        <DescriptionsItem label="当前环境">
          {{ GATEWAY_URL ? '生产（直连网关）' : '开发（vite proxy）' }}
        </DescriptionsItem>
        <DescriptionsItem label="当前登录">
          {{ auth.user?.nickname }} ({{ auth.user?.email }})
        </DescriptionsItem>
        <DescriptionsItem label="API 前缀">
          /api/demo/*
        </DescriptionsItem>
      </Descriptions>
      <p style="color: var(--text-tertiary); margin-top: 16px; font-size: 13px;">
        生产部署时在前端构建环境变量中设置 <code>VITE_GATEWAY_URL=https://your-gateway.example.com</code>
        （在 <code>.env.production</code> 中），构建后浏览器跨域直连网关。
      </p>
    </Card>
  </div>
</template>
