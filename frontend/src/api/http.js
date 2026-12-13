// Axios 实例与后端统一 ApiResponse 解包封装（全局错误统一提示）
// 调用方：src/api/t21Api.js。
import axios from 'axios'

const baseURL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1'

export const http = axios.create({
  baseURL,
  timeout: 15000
})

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
    const serverMsg = error?.response?.data?.message
    const status = error?.response?.status
    const err = new Error(serverMsg || error.message || '网络请求失败')
    err.status = status
    return Promise.reject(err)
  }
)
