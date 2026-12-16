// 根据当前页面协议与主机自动拼接同源 WS 地址，支持单端口与局域网访问
function resolveDefaultWsUrl() {
  if (typeof window !== 'undefined' && window.location?.host) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${protocol}//${window.location.host}/ws/simulation`
  }
  return 'ws://127.0.0.1:8000/ws/simulation'
}

// WebSocket 实时推送客户端类：维护与后端 /ws/simulation 的长连接、心跳保活与断线自动重连
// 调用方：src/stores/systemStore.js（initWebSocket 实例化）。
export class SimulationWsClient {
  /** 初始化 WS 地址及消息/连接状态回调。 */
  constructor(onMessage, onStatusChange) {
    this.url = import.meta.env.VITE_WS_URL || resolveDefaultWsUrl()
    this.onMessage = onMessage
    this.onStatusChange = onStatusChange
    this.ws = null
    this.pingTimer = null
    this.reconnectTimer = null
    // 标记是否为主动关闭，防止组件销毁后仍触发 3 秒自动重连死循环
    this.manualClose = false
  }

  /** 建立 WebSocket 连接并绑定收消息、断线重连事件；给 systemStore.initWebSocket 调用。 */
  connect() {
    this.manualClose = false
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    this.onStatusChange('connecting')
    this.ws = new WebSocket(this.url)

    this.ws.onopen = () => {
      this.onStatusChange('connected')
      this.startPing()
    }

    this.ws.onmessage = (event) => {
      try {
        const frame = JSON.parse(event.data)
        this.onMessage(frame)
      } catch {
        // 忽略非法 JSON 帧，防止单条坏数据打断实时推送
      }
    }

    this.ws.onclose = () => {
      this.stopPing()
      this.onStatusChange('disconnected')
      if (!this.manualClose) {
        this.reconnectTimer = setTimeout(() => this.connect(), 3000)
      }
    }

    this.ws.onerror = () => {
      this.onStatusChange('disconnected')
    }
  }

  /** 每 15 秒发送一次 ping 心跳保活，防止长时间无操作被浏览器/代理断开；仅供 connect 调用。 */
  startPing() {
    this.stopPing()
    this.pingTimer = setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send('ping')
      }
    }, 15000)
  }

  /** 清理心跳定时器；仅供 onclose 与 close 调用。 */
  stopPing() {
    if (this.pingTimer) {
      clearInterval(this.pingTimer)
      this.pingTimer = null
    }
  }

  /** 主动关闭连接并清理全部定时器；供页面卸载或手动断开时调用。 */
  close() {
    this.manualClose = true
    this.stopPing()
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.ws) {
      this.ws.close()
      this.ws = null
    }
  }
}
