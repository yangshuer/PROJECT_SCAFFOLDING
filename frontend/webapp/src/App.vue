<script setup lang="ts">
import { ConfigProvider } from 'ant-design-vue'

// 注入品牌 token：Ant Design 默认主色 #1677FF（中性占位，clone 后按需改），让全站 Ant 组件吃品牌色。
const theme = {
  token: {
    colorPrimary: '#1677FF',
    borderRadius: 8,
  },
}
</script>

<template>
  <ConfigProvider :theme="theme">
    <router-view />
  </ConfigProvider>
</template>
