// 统一 Axios HTTP 客户端：从环境变量读取后端地址并自动解包 ApiResponse
// 调用方：src/api/t21Api.js（所有接口请求统一经由本实例发出，避免页面硬编码 URL）。
import axios from 'axios'

// 优先使用 .env.development 中的 VITE_API_BASE_URL，兜底本地 8000 端口
const baseURL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1'

// 创建共享 Axios 实例，设置 15 秒超时以兼容多目标优化与批量实验耗时
export const http = axios.create({
  baseURL,
  timeout: 15000
})

// 响应拦截器：自动解包后端统一 {code, message, data}，非 0 业务码或 HTTP 异常统一转为 Error
http.interceptors.response.use(
  (response) => {
    const body = response.data
    if (body && typeof body === 'object' && 'code' in body) {
      if (body.code === 0) {
        return body.data
      }
      return Promise.reject(new Error(body.message || `业务错误 (${body.code})`))
    }
    return body
  },
  (error) => {
    // 透传 HTTP 状态码到 err.status，方便 OrdersResourcesView 识别成员 C 接口是否 404
    const serverMsg = error?.response?.data?.message
    const status = error?.response?.status
    const err = new Error(serverMsg || error.message || '网络请求失败')
    err.status = status
    return Promise.reject(err)
  }
)
