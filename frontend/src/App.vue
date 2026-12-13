<!-- 根组件：统一承载 MainLayout 工业控制台主框架（所有页面均在其中切换）
     调用方：src/main.js 挂载渲染。 -->
<template>
  <!-- 控制台主布局（包含深蓝侧边栏、顶栏时钟及 router-view 内容区） -->
  <MainLayout />
</template>

<script setup>
// 引入主布局组件
import MainLayout from '@/layouts/MainLayout.vue'
</script>
