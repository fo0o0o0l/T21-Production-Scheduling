// Vue 3 应用启动入口：注册 Pinia 状态库、Vue Router 路由与 Element Plus UI 组件库
// 调用方：frontend/index.html 入口脚本加载。
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import { router } from './router'
import './assets/main.css'

// 创建根应用实例并依次挂载全局插件后渲染到 #app
const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
